import { useCallback, useEffect, useRef, useState } from 'react';
import { AppState, Linking, Pressable, RefreshControl, StyleSheet, View } from 'react-native';
import * as Crypto from 'expo-crypto';
import * as Clipboard from 'expo-clipboard';
import { ApiError, type FundMeApi } from '../api';
import { WalletLines } from '../artwork';
import { LinearGradient } from 'expo-linear-gradient';
import { amountInput, dateTime, money, parseAmount } from '../domain';
import { clearProtected, readProtected, writeProtected } from '../protectedStorage';
import { strings as s } from '../strings';
import { brand, useTheme } from '../theme';
import type { FundingIntent } from '../types';
import { AmountRow, Button, Card, Copy, Field, Icon, Notice, Page, styles } from '../ui';
import { messageFor, type WalletState } from '../useWallet';
import { useBalanceVisibility } from './HomeScreen';
import { Columns, useLayout } from '../layout';

/** The device saves these exact inputs so a retry can identify the original request. */
type Attempt = { key: string; amount_minor: number; email: string };

// A history row displays the amount and reference from the server. Only a credited deposit gets a plus sign.
export function DepositRow({ intent, onOpen }: { intent: FundingIntent; onOpen?: () => void }) {
  const { colors } = useTheme();
  return <View style={{ paddingVertical: 16, gap: 5, borderBottomWidth: 1, borderBottomColor: colors.border }}>
    <View style={styles.row}><Copy style={{ fontWeight: '600' }}>{s.funding.deposit}</Copy>
      <Copy style={{ fontWeight: '700', color: intent.status === 'credited' ? colors.primary : colors.text }}>{intent.status === 'credited' ? '+ ' : ''}{money(intent.amount_minor)}</Copy></View>
    <Copy muted style={styles.small}>{dateTime(intent.created_at)}</Copy>
    <Copy style={{ fontSize: 12, color: intent.status === 'credited' ? colors.primary : colors.muted }}>{s.funding[intent.status === 'created' ? 'creating' : intent.status]}</Copy>
    <Copy selectable muted style={{ fontSize: 10 }}>{intent.reference}</Copy>
    {onOpen && intent.status === 'pending' && intent.checkout_url && <Button label={s.funding.reopen} variant="quiet" compact onPress={onOpen} icon="open-outline" />}
  </View>;
}

function PaymentHelp({ reference, email }: { reference: string; email?: string | null }) {
  const [message, setMessage] = useState('');
  return <View style={{ gap: 6 }}>
    <Button label={s.funding.copyReference} variant="quiet" compact icon="copy-outline" onPress={async () => {
      try { setMessage(await Clipboard.setStringAsync(reference) ? s.funding.copiedReference : s.common.shareError); }
      catch { setMessage(s.common.shareError); }
    }} />
    {email && <Button label={s.funding.contactSupport} variant="secondary" compact icon="mail-outline" onPress={() => {
      const subject = encodeURIComponent(`fundMe · ${s.funding.reference} ${reference}`);
      void Linking.openURL(`mailto:${encodeURIComponent(email).replace('%40', '@')}?subject=${subject}`).catch(() => setMessage(`${s.funding.emailUnavailable} ${email}.`));
    }} />}
    {!!message && <Copy accessibilityLiveRegion="polite" selectable muted style={styles.small}>{message}</Copy>}
  </View>;
}

export function FundingScreen({ demo, api, namespace, accountEmail, onResumeDraft }: { demo: WalletState; api: FundMeApi; namespace: string; accountEmail?: string | null; onResumeDraft?: () => void }) {
  const { colors } = useTheme();
  const { desktop } = useLayout();
  const balance = useBalanceVisibility();
  const [amount, setAmount] = useState('');
  const [email, setEmail] = useState(accountEmail ?? '');
  // The device can have a saved attempt before it receives an intent from the server.
  const [attempt, setAttempt] = useState<Attempt | null>(null);
  const [intent, setIntent] = useState<FundingIntent | null>(null);
  const [items, setItems] = useState<FundingIntent[]>([]);
  const [historyLoaded, setHistoryLoaded] = useState(false);
  const [cursor, setCursor] = useState<string | null>(null);
  const [ready, setReady] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const mounted = useRef(true);
  const current = useRef<Attempt | null>(null);
  // Refs update immediately between renders. These two guards allow one read and one user action at a time.
  const task = useRef(false);
  const action = useRef(false);
  const expanded = useRef(false);
  const key = `fundme:funding:${namespace}`;
  const wallet = demo.snapshot!.wallet;
  const available = demo.snapshot!.config.funding_available;
  const restriction = demo.snapshot!.config.funding_unavailable_reason;

  // Read deposit history and reconcile the local attempt with the server's record under the same key.
  const refresh = useCallback(async (after?: string, background = false) => {
    if (task.current) return;
    task.current = true;
    try {
      // Background checks update the active deposit without replacing pages the
      // reader has already opened. Pull-to-refresh deliberately restarts the list.
      if (!background || !expanded.current) {
        const page = await api.fundingHistory(after);
        if (!mounted.current) return;
        setItems((previous) => after ? [...previous, ...page.items.filter((item) => !previous.some((old) => old.id === item.id))] : page.items);
        setCursor(page.next_cursor);
        setHistoryLoaded(true);
        expanded.current = Boolean(after);
      }
      if (current.current) {
        const lookupKey = current.current.key;
        try {
          const saved = await api.fundingByKey(lookupKey);
          if (mounted.current) {
            if (current.current?.key === lookupKey) setIntent(saved);
            setItems((previous) => previous.map((item) => item.id === saved.id ? saved : item));
          }
        } catch (problem) { if (!(problem instanceof ApiError && problem.code === 'funding_not_found')) throw problem; }
      }
    } catch (problem) { if (mounted.current) setError(messageFor(problem)); }
    finally { task.current = false; }
  }, [api]);

  useEffect(() => {
    mounted.current = true;
    void (async () => {
      try {
        const raw = await readProtected(key);
        if (raw) {
          const saved = JSON.parse(raw) as Attempt;
          if (!/^[A-Za-z0-9_-]{16,128}$/.test(saved.key) || !Number.isSafeInteger(saved.amount_minor) || typeof saved.email !== 'string') throw new Error(s.funding.storageError);
          current.current = saved;
          if (mounted.current) { setAttempt(saved); setAmount(amountInput(saved.amount_minor)); setEmail(saved.email); }
        }
        if (mounted.current) setReady(true);
      } catch { if (mounted.current) setError(s.funding.storageError); }
      if (mounted.current) await refresh();
    })();
    const timer = setInterval(() => { if (AppState.currentState === 'active') void refresh(undefined, true); }, 8_000);
    const foreground = AppState.addEventListener('change', (state) => { if (state === 'active') void refresh(undefined, true); });
    return () => { mounted.current = false; clearInterval(timer); foreground.remove(); };
  }, [key, refresh]);
  useEffect(() => { if (intent?.status === 'credited') void demo.refresh(); }, [intent?.status]);

  async function create() {
    if (action.current || !ready || !available) return;
    const minor = current.current?.amount_minor ?? parseAmount(amount);
    if (minor === null || minor < 10_000 || minor > 100_000_000) { setError(s.funding.amountError); return; }
    if (!current.current && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) { setError(s.funding.emailError); return; }
    action.current = true; setBusy(true); setError(null);
    try {
      const saved = current.current ?? { key: Crypto.randomUUID(), amount_minor: minor, email: email.trim() };
      // Persist before the request. Reopening only reads; a retry reuses this key.
      if (!current.current) await writeProtected(key, JSON.stringify(saved));
      current.current = saved; setAttempt(saved);
      const result = await api.createFunding(saved.key, saved.amount_minor, saved.email);
      if (mounted.current) setIntent(result);
      await refresh();
    } catch (problem) {
      let message = messageFor(problem);
      // These responses establish that the request was rejected. A timeout leaves its outcome unknown.
      if (problem instanceof ApiError && (
        (problem.status === 422 && ['invalid_request', 'invalid_idempotency_key'].includes(problem.code))
        || (problem.status === 409 && problem.code === 'wallet_mode_mismatch')
        || (problem.status === 503 && ['funding_unavailable', 'restore_review_required', 'worker_unavailable'].includes(problem.code))
      )) {
        const fields = problem.details.fields;
        if (Array.isArray(fields) && fields.some((field) => field?.path?.at(-1) === 'email')) message = s.funding.emailError;
        try { await clearAttempt(); }
        catch { message = s.funding.storageError; }
        if (problem.status !== 422) void demo.refresh();
      }
      if (mounted.current) setError(message);
    }
    finally { action.current = false; if (mounted.current) setBusy(false); }
  }
  async function clearAttempt() {
    await clearProtected(key);
    current.current = null;
    if (mounted.current) { setAttempt(null); setIntent(null); }
  }
  async function reset() {
    // Starting another payment clears the local form. The worker can still verify the old reference.
    if (action.current || !intent) return;
    action.current = true; setBusy(true); setError(null);
    try { await clearAttempt(); setAmount(''); }
    catch (problem) { setError(messageFor(problem)); }
    finally { action.current = false; setBusy(false); }
  }
  // A newly created intent may still be waiting for its link. A pending payment can request another provider check.
  async function check() {
    if (!intent || action.current) return;
    action.current = true; setBusy(true); setError(null);
    try {
      if (intent.status !== 'created') await api.request(`/funding/${intent.id}/refresh`, { method: 'POST' });
      await refresh();
      await demo.refresh();
    }
    catch (problem) { setError(messageFor(problem)); }
    finally { action.current = false; setBusy(false); }
  }
  // The link leaves fundMe for the payment provider. A later status read tells the screen whether money arrived.
  function openCheckout(link: string | null) {
    if (!link || !/^https:\/\/checkout\.flutterwave\.com\//.test(link)) { setError(s.funding.checkoutError); return; }
    void Linking.openURL(link).catch(() => setError(s.funding.checkoutError));
  }

  return <Page refreshControl={<RefreshControl refreshing={busy} onRefresh={() => { void refresh(); void demo.refresh(); }} tintColor={colors.primary} />}>
    <Columns ratio={1} testID="funding-columns" secondary={
      <View style={[{ gap: 18 }, desktop && { padding: 24, borderRadius: 20, backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.border, minHeight: 270 }]}>
        <Copy accessibilityRole="header" style={{ fontSize: 18, fontWeight: '700' }}>{s.funding.activity}</Copy>
        {items.length ? items.map((item) => <View key={item.id}>
          <DepositRow intent={item} onOpen={available && demo.online && item.id !== intent?.id ? () => openCheckout(item.checkout_url) : undefined} />
          {item.id !== intent?.id && (item.status === 'pending' || item.status === 'review') &&
            <PaymentHelp reference={item.reference} email={demo.snapshot!.config.support_email} />}
        </View>) : historyLoaded ? <Copy muted>{s.history.noDepositsHint}</Copy> : !error && <Copy muted>{s.history.loading}</Copy>}
        {cursor && <Button label={s.history.loadMore} variant="secondary" onPress={() => { void refresh(cursor); }} disabled={!demo.online} />}
      </View>
    }>
    <LinearGradient colors={brand.balanceGradient} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }}
      style={{ borderRadius: 22, padding: 22, overflow: 'hidden', minHeight: 157, justifyContent: 'center' }}>
      <View pointerEvents="none" style={StyleSheet.absoluteFill}><WalletLines /></View>
      <View style={[styles.row, { justifyContent: 'flex-start', gap: 3 }]}>
        <Copy style={{ color: brand.onNavyMuted, fontWeight: '500' }}>{s.funding.balance}</Copy>
        <Pressable accessibilityRole="button" accessibilityLabel={balance.visible ? s.home.hide : s.home.show} onPress={balance.toggle} style={styles.iconButton}>
          <Icon name={balance.visible ? 'eye-outline' : 'eye-off-outline'} size={18} color={brand.onNavyMuted} />
        </Pressable>
      </View>
      <Copy style={{ color: brand.onNavy, fontSize: 34, lineHeight: 44, fontWeight: '600', letterSpacing: balance.visible ? -1.4 : 4 }}>{balance.visible ? money(wallet.available_minor) : '••••••'}</Copy>
      {wallet.is_demo && <Copy style={[styles.small, { color: brand.onNavyMuted }]}>{s.common.testFunds}</Copy>}
    </LinearGradient>
    {balance.visible && wallet.reserved_minor > 0 && <AmountRow label={s.funding.reserved} value={money(wallet.reserved_minor)} />}
    {error && <Notice tone="warning">{error}</Notice>}
    {onResumeDraft && <Button label={s.compose.resumeDraft} variant="secondary" icon="arrow-back" onPress={onResumeDraft} />}
    {!available && <Notice>{(restriction && s.errors[restriction]) || s.funding.unavailable}</Notice>}
    {(available || intent) && <Card>
      <Copy accessibilityRole="header" style={{ fontSize: 19, fontWeight: '700' }}>{s.funding.fund}</Copy>
      {intent ? <>
        <Copy accessibilityLiveRegion="polite" style={{ fontWeight: '600', color: colors.primary }}>{s.funding[intent.status === 'created' ? 'creating' : intent.status]}</Copy>
        <AmountRow label={s.funding.amount} value={money(intent.amount_minor)} strong />
        {intent.status === 'created' && <Copy muted>{Date.now() - Date.parse(intent.created_at) > 30_000 ? s.funding.delayedHint : s.funding.preparingHint}</Copy>}
        {intent.status === 'pending' && <Copy muted>{s.funding.pendingHint}</Copy>}
        {intent.status === 'review' && <Copy muted>{s.funding.reviewHint}</Copy>}
        <Copy muted style={styles.small}>{s.funding.reference}</Copy><Copy selectable style={{ fontSize: 12 }}>{intent.reference}</Copy>
        {available && intent.checkout_url && intent.status === 'pending' && <Button label={s.funding.open} onPress={() => openCheckout(intent.checkout_url)} disabled={!demo.online} icon="open-outline" />}
        {intent.status !== 'credited' ? <>
          <Button label={intent.status === 'created' ? s.funding.refreshCheckout : s.funding.check} onPress={() => { void check(); }} variant="secondary" loading={busy} disabled={!demo.online} />
          <PaymentHelp key={intent.reference} reference={intent.reference} email={demo.snapshot!.config.support_email} />
          {available && <><Button label={s.funding.startAnother} onPress={() => { void reset(); }} variant="quiet" disabled={busy} />
          <Copy muted style={styles.small}>{s.funding.anotherHint}</Copy></>}
        </>
          : available && <Button label={s.funding.another} onPress={() => { void reset(); }} loading={busy} />}
      </> : <>
        {attempt && <Notice>{s.funding.recoveryHint}</Notice>}
        <Field label={s.funding.amount} value={amount} onChangeText={setAmount} keyboardType="decimal-pad" placeholder="1000" editable={!attempt && !busy} maxLength={12} />
        <Field label={s.funding.email} value={email} onChangeText={setEmail} keyboardType="email-address" autoCapitalize="none" autoCorrect={false} placeholder={s.funding.emailPlaceholder} editable={!attempt && !busy} maxLength={254} />
        <Button label={attempt ? s.funding.retry : s.funding.create} onPress={() => { void create(); }} loading={busy} disabled={!ready || !demo.online} />
      </>}
      <Copy muted style={styles.small}>{s.funding.verified}</Copy>
    </Card>}
    </Columns>
  </Page>;
}
