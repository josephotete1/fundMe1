import { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, RefreshControl, Switch, View } from 'react-native';
import type { FundMeApi } from '../api';
import { amountInput, dateTime, localPhone, parseAmount } from '../domain';
import type { Session } from '../session';
import { strings as s } from '../strings';
import { useTheme } from '../theme';
import { Button, Card, Chip, Copy, Field, Icon, Notice, Page, PinInput, styles } from '../ui';
import { messageFor } from '../useWallet';
import { deviceBiometricsAvailable, enrollDeviceBiometrics, revokeDeviceBiometrics } from '../deviceConfirmation';
import { enablePushNotifications } from '../pushNotifications';
import { saveLocale, useLocale } from '../locale';
import { Columns, useLayout } from '../layout';

type Device = { device_id: string; name: string; current: boolean; authorized_at: string; revoked_at: string | null };
type Preferences = { low_balance_threshold_minor: number; notifications_enabled: boolean };
type Notification = { id: string; kind: 'batch_final' | 'low_balance'; batch_id: string | null; successful_count: number; failed_count: number; created_at: string; read_at: string | null };

export function SettingsScreen({ session, onReplaceRecovery }: { session: Session; onReplaceRecovery: () => void }) {
  const locale = useLocale();
  const { desktop } = useLayout();
  const { colors, name, setTheme } = useTheme();
  const [devices, setDevices] = useState<Device[] | null>(null);
  const [pin, setPin] = useState('');
  const [revoking, setRevoking] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [threshold, setThreshold] = useState('');
  const [enabled, setEnabled] = useState(true);
  const [preferencesReady, setPreferencesReady] = useState(false);
  const [saved, setSaved] = useState(false);
  const [biometricsSupported, setBiometricsSupported] = useState(false);
  const [biometricEditing, setBiometricEditing] = useState(false);
  const [biometricPin, setBiometricPin] = useState('');
  const [securityNotice, setSecurityNotice] = useState<string | null>(null);
  const account = session.account!;
  useEffect(() => { void deviceBiometricsAvailable().then(setBiometricsSupported); }, []);
  async function saveBiometrics() {
    setBusy(true); setError(null); setSecurityNotice(null);
    const value = biometricPin; setBiometricPin('');
    try {
      if (account.biometrics_enrolled) await revokeDeviceBiometrics(session.api, account, value);
      else await enrollDeviceBiometrics(session.api, account, value);
      await session.refreshAccount(); setBiometricEditing(false); setSecurityNotice(s.profile.biometricSaved);
    } catch (problem) { setError(messageFor(problem)); }
    finally { setBusy(false); }
  }
  async function enablePush() {
    setBusy(true); setError(null); setSecurityNotice(null);
    try { await enablePushNotifications(session.api); setSecurityNotice(s.profile.pushSaved); }
    catch (problem) { setError(messageFor(problem)); }
    finally { setBusy(false); }
  }
  useEffect(() => {
    let cancelled = false;
    void session.api.request<Preferences>('/preferences').then((value) => {
      if (!cancelled) {
        setThreshold(value.low_balance_threshold_minor ? amountInput(value.low_balance_threshold_minor) : '');
        setEnabled(value.notifications_enabled); setPreferencesReady(true);
      }
    }).catch((problem: unknown) => { if (!cancelled) setError(messageFor(problem)); });
    return () => { cancelled = true; };
  }, [session.api]);
  // Convert the displayed low-balance threshold to kobo before saving the account preference.
  async function savePreferences() {
    const amount = threshold.trim() ? parseAmount(threshold) : 0;
    if (amount === null || amount < 0 || amount > 100_000_000) { setError(s.profile.thresholdError); return; }
    setBusy(true); setError(null); setSaved(false);
    try {
      await session.api.request('/preferences', { method: 'POST', body: JSON.stringify({ low_balance_threshold_minor: amount, notifications_enabled: enabled }) });
      setSaved(true);
    } catch (problem) { setError(messageFor(problem)); }
    finally { setBusy(false); }
  }
  async function loadDevices() {
    setBusy(true); setError(null);
    try { setDevices(await session.api.request<Device[]>('/auth/devices')); }
    catch (problem) { setError(messageFor(problem)); }
    finally { setBusy(false); }
  }
  // Revocation requires the PIN and may end this session if the selected device is the current one.
  async function revoke() {
    if (!revoking) return;
    setBusy(true); setError(null);
    try { await session.revoke(revoking, pin); setRevoking(null); setPin(''); if (revoking !== account.device_id) await loadDevices(); }
    catch (problem) { setError(messageFor(problem)); setPin(''); }
    finally { setBusy(false); }
  }
  return <Page>
    <View style={{ alignItems: 'center', flexDirection: desktop ? 'row' : 'column', gap: desktop ? 20 : 8, paddingVertical: 13 }}>
      <View style={{ alignItems: 'center', flexDirection: desktop ? 'row' : 'column', gap: desktop ? 20 : 8 }}>
      <View style={{ height: 76, width: 76, borderRadius: 38, backgroundColor: colors.primarySoft, alignItems: 'center', justifyContent: 'center' }}>
        <Copy style={{ fontSize: 30, lineHeight: 38, fontWeight: '700', color: colors.primary }}>{account.name.slice(0, 1).toUpperCase()}</Copy>
      </View>
      <View style={{ gap: 5, alignItems: desktop ? 'flex-start' : 'center' }}>
        <Copy style={{ fontSize: 21, lineHeight: 29, fontWeight: '700' }}>{account.name}</Copy>
        <Copy muted>{localPhone(account.phone_number)}</Copy>
        {account.email && <Copy muted selectable>{account.email}</Copy>}
      </View>
      </View>
    </View>
    <Columns ratio={1} testID="settings-columns" secondary={<>
    <Card>
      <View style={[styles.row, { justifyContent: 'flex-start' }]}><Icon name="notifications-outline" color={colors.primary} />
        <Copy style={{ fontWeight: '700', fontSize: 16 }}>{s.profile.notifications}</Copy></View>
      {preferencesReady ? <>
        <View style={styles.row}><Copy style={{ flex: 1 }}>{s.profile.inAppNotifications}</Copy>
          <Switch accessibilityLabel={s.profile.inAppNotifications} value={enabled} disabled={busy}
            onValueChange={(value) => { setEnabled(value); setSaved(false); }} trackColor={{ false: colors.border, true: colors.primary }} /></View>
        <Field label={s.profile.threshold} placeholder="0.00" keyboardType="decimal-pad" value={threshold} maxLength={12}
          onChangeText={(value) => { setThreshold(value); setSaved(false); }} hint={s.profile.thresholdOff} />
        <Copy muted style={styles.small}>{s.profile.thresholdHint}</Copy>
        <Button label={s.profile.save} variant="secondary" onPress={() => { void savePreferences(); }} loading={busy} />
        <Button label={s.profile.pushEnable} variant="quiet" disabled={busy || !enabled} onPress={() => { void enablePush(); }} />
        {saved && <Copy style={{ color: colors.primary, fontSize: 12 }} accessibilityLiveRegion="polite">{s.profile.saved}</Copy>}
      </> : <Copy muted>{error ?? s.common.loading}</Copy>}
    </Card>
    <Card>
      <View style={[styles.row, { justifyContent: 'flex-start' }]}><Icon name="color-palette-outline" color={colors.primary} />
        <Copy style={{ fontWeight: '700', fontSize: 16 }}>{s.profile.appearance}</Copy></View>
      <View style={styles.wrap}><Chip label={s.profile.light} selected={name === 'light'} onPress={() => setTheme('light')} />
        <Chip label={s.profile.dark} selected={name === 'dark'} onPress={() => setTheme('dark')} /></View>
    </Card>
    <Card>
      <Copy style={{ fontWeight: '600' }}>{s.profile.language}</Copy>
      <View style={styles.wrap}>{(['en-NG', 'fr-NG'] as const).map((value) => <Chip key={value} label={value === 'en-NG' ? 'English' : 'Français'} selected={locale === value}
        onPress={() => { void saveLocale(value).catch(() => setError(s.common.languageError)); }} />)}</View>
    </Card>
    </>}>
    <Card>
      <View style={[styles.row, { justifyContent: 'flex-start' }]}><Icon name="shield-checkmark-outline" color={colors.primary} />
        <Copy style={{ fontWeight: '700', fontSize: 16 }}>{s.profile.security}</Copy></View>
      <Copy muted style={styles.small}>{s.profile.deviceHint}</Copy>
      <Button label={s.profile.devices} variant="secondary" onPress={() => { void loadDevices(); }} loading={busy && !revoking} />
      <Button label={s.auth.backupAction} variant="quiet" compact disabled={busy} onPress={onReplaceRecovery} />
      <Copy style={{ fontWeight: '600' }}>{s.profile.biometrics}</Copy>
      {biometricsSupported && account.biometrics_available ? <>
        <Copy muted style={styles.small}>{s.profile.biometricDescription}</Copy>
        <Button label={account.biometrics_enrolled ? s.profile.biometricDisable : s.profile.biometricEnable}
          variant="secondary" disabled={busy} onPress={() => { setBiometricEditing(true); setBiometricPin(''); }} />
        {biometricEditing && <View style={{ gap: 10 }}>
          <PinInput label={s.profile.biometricPin} value={biometricPin} onChangeText={setBiometricPin} disabled={busy} />
          <Button label={s.common.continue} loading={busy} disabled={biometricPin.length !== 6} onPress={() => { void saveBiometrics(); }} />
          <Button label={s.common.cancel} variant="quiet" disabled={busy} onPress={() => { setBiometricEditing(false); setBiometricPin(''); }} />
        </View>}
      </> : <Copy muted style={styles.small}>{s.profile.biometricHint}</Copy>}
      {securityNotice && <Copy accessibilityLiveRegion="polite" style={{ color: colors.primary }}>{securityNotice}</Copy>}
      {devices?.map((device) => <View key={device.device_id} style={{ paddingTop: 9, gap: 6, borderTopWidth: 1, borderTopColor: colors.border }}>
        <View style={styles.row}><Copy style={{ fontWeight: '600' }}>{device.name}</Copy>
          <Copy muted style={styles.small}>{device.revoked_at ? s.profile.revoked : device.current ? s.profile.current : ''}</Copy></View>
        <Copy muted style={styles.small}>{dateTime(device.authorized_at)}</Copy>
        {!device.revoked_at && <Button label={s.profile.revoke} variant="quiet" compact onPress={() => setRevoking(device.device_id)} />}
      </View>)}
      {revoking && <View style={{ gap: 10 }}>
        <PinInput label={s.profile.revokePin} value={pin} onChangeText={setPin} disabled={busy} />
        <Button label={s.profile.revokeTitle} variant="danger" disabled={pin.length !== 6} loading={busy} onPress={() => { void revoke(); }} />
        <Button label={s.common.cancel} variant="quiet" compact disabled={busy} onPress={() => { setRevoking(null); setPin(''); }} />
      </View>}
    </Card>
    </Columns>
    {error && <Notice tone="error">{error}</Notice>}
    <Button label={s.auth.signout} variant="danger" icon="log-out-outline" disabled={busy} onPress={() => {
      setBusy(true); void session.logout().catch((problem: unknown) => setError(messageFor(problem))).finally(() => setBusy(false));
    }} />
    {account.is_test_wallet && <Copy muted style={[styles.small, { textAlign: 'center' }]}>{s.profile.testHint}</Copy>}
    <Copy muted style={[styles.small, { textAlign: 'center' }]}>{s.profile.version}</Copy>
  </Page>;
}

// Page through account notifications and let the user open the batch linked to a notification.
export function NotificationsScreen({ api, onBatch }: { api: FundMeApi; onBatch: (id: string) => void }) {
  const { colors } = useTheme();
  const [items, setItems] = useState<Notification[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const active = useRef(false);
  const pending = useRef(false);
  const load = useCallback(async (after?: string) => {
    if (pending.current) return;
    pending.current = true; setBusy(true); setError(null);
    try {
      const page = await api.request<{ items: Notification[]; next_cursor: string | null }>(`/notifications${after ? `?cursor=${encodeURIComponent(after)}` : ''}`);
      if (active.current) {
        setItems((previous) => after ? [...previous, ...page.items.filter((item) => !previous.some((entry) => entry.id === item.id))] : page.items);
        setCursor(page.next_cursor);
      }
    } catch (problem) { if (active.current) setError(messageFor(problem)); }
    finally { pending.current = false; if (active.current) setBusy(false); }
  }, [api]);
  useEffect(() => { active.current = true; void load(); return () => { active.current = false; }; }, [load]);
  async function markRead() {
    if (pending.current) return;
    setBusy(true); pending.current = true;
    try {
      await api.request('/notifications/read', { method: 'POST' });
      if (active.current) setItems((previous) => previous.map((item) => ({ ...item, read_at: new Date().toISOString() })));
    } catch (problem) { if (active.current) setError(messageFor(problem)); }
    finally { pending.current = false; if (active.current) setBusy(false); }
  }
  return <Page refreshControl={<RefreshControl refreshing={busy} onRefresh={() => { void load(); }} tintColor={colors.primary} />}>
    {items.some((item) => !item.read_at) && <Button label={s.notifications.markRead} variant="quiet" compact disabled={busy} onPress={() => { void markRead(); }} />}
    {error && <Notice tone="warning">{error}</Notice>}
    {items.length ? items.map((item) => <Pressable key={item.id} accessibilityRole={item.batch_id ? 'button' : undefined}
      onPress={() => { if (item.batch_id) onBatch(item.batch_id); }} disabled={!item.batch_id}>
      <Card style={{ backgroundColor: item.read_at ? colors.surface : colors.primarySoft }}>
        <View style={[styles.row, { justifyContent: 'flex-start' }]}><Icon name={item.kind === 'batch_final' ? 'checkmark-circle-outline' : 'wallet-outline'} color={colors.primary} />
          <Copy style={{ fontWeight: '600', flex: 1 }}>{item.kind === 'batch_final' ? s.notifications.finalTitle : s.notifications.lowTitle}</Copy></View>
        <Copy muted>{item.kind === 'batch_final' ? s.notifications.finalBody(item.successful_count, item.failed_count) : s.notifications.lowBody}</Copy>
        <Copy muted style={styles.small}>{dateTime(item.created_at)}</Copy>
      </Card>
    </Pressable>) : busy ? <ActivityIndicator accessibilityLabel={s.notifications.loading} color={colors.primary} style={{ marginTop: 60 }} /> : <View style={{ alignItems: 'center', gap: 12, paddingVertical: 80 }}>
      <Icon name="notifications-outline" color={colors.primary} size={39} />
      <Copy style={{ fontWeight: '700', fontSize: 19 }}>{s.notifications.empty}</Copy>
      <Copy muted style={{ textAlign: 'center', maxWidth: 280 }}>{s.notifications.emptyHint}</Copy>
    </View>}
    {cursor && <Button label={s.history.loadMore} variant="secondary" loading={busy} onPress={() => { void load(cursor); }} />}
    {error && <Button label={s.common.retry} variant="quiet" onPress={() => { void load(); }} disabled={busy} />}
  </Page>;
}
