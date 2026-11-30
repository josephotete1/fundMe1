import { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, BackHandler, KeyboardAvoidingView, Modal, Platform, Pressable, ScrollView, Share, StyleSheet, View } from 'react-native';
import { StatusBar } from 'expo-status-bar';
import { useFonts } from 'expo-font';
import * as Clipboard from 'expo-clipboard';
import { SafeAreaProvider, SafeAreaView } from 'react-native-safe-area-context';
import { dateTime, receiptText } from './src/domain';
import { loadTheme, saveTheme } from './src/storage';
import { palettes, ThemeContext, useTheme } from './src/theme';
import { strings as s } from './src/strings';
import { Button, Card, Copy, Heading, Icon, IconButton, Notice, Page, styles } from './src/ui';
import { messageFor, useWallet } from './src/useWallet';
import { useSession } from './src/session';
import type { AuthMode, Session } from './src/session';
import type { Account, Batch, Recipient, ThemeName } from './src/types';
import { PrivacyContext } from './src/privacy';
import { AuthScreen, RecoveryCodeScreen, WelcomeScreen } from './src/screens/AuthScreen';
import { HomeScreen } from './src/screens/HomeScreen';
import { ComposeScreen } from './src/screens/ComposeScreen';
import { ReviewScreen } from './src/screens/ReviewScreen';
import { ResultScreen } from './src/screens/ResultScreen';
import { HistoryScreen } from './src/screens/HistoryScreen';
import { RecoveryScreen } from './src/screens/RecoveryScreen';
import { NotificationsScreen, SettingsScreen } from './src/screens/SettingsScreen';
import { FundingScreen } from './src/screens/FundingScreen';
import { loadLocale, useLocale } from './src/locale';
import { useLayout } from './src/layout';
import { DesktopNavigation } from './src/DesktopNavigation';
import type { NavigationDestination } from './src/DesktopNavigation';

type Route = { name: NavigationDestination | 'review' | 'recovery' | 'notifications'; receipts?: boolean; fromRecharge?: boolean }
  | { name: 'compose'; edit?: number }
  | { name: 'result'; id: string };
type Sheet = { title: string; text: string };

// The root decides whether to show sign-in, the one-time recovery code, or the signed-in workspace.
export default function App() {
  const { desktop } = useLayout();
  const locale = useLocale();
  const session = useSession();
  const [authRoute, setAuthRoute] = useState<AuthMode | 'welcome'>('welcome');
  const [theme, setThemeState] = useState<ThemeName>('light');
  const [themeWarning, setThemeWarning] = useState<string | null>(null);
  const [openedAccount, setOpenedAccount] = useState<string | null>(null);
  const [fontsLoaded, fontError] = useFonts({
    Inter_400Regular: require('@expo-google-fonts/inter/400Regular/Inter_400Regular.ttf'),
    Inter_500Medium: require('@expo-google-fonts/inter/500Medium/Inter_500Medium.ttf'),
    Inter_600SemiBold: require('@expo-google-fonts/inter/600SemiBold/Inter_600SemiBold.ttf'),
    Inter_700Bold: require('@expo-google-fonts/inter/700Bold/Inter_700Bold.ttf'),
    Inter_800ExtraBold: require('@expo-google-fonts/inter/800ExtraBold/Inter_800ExtraBold.ttf'),
  });
  const colors = palettes[theme];
  useEffect(() => { void loadTheme().then(setThemeState); }, []);
  useEffect(() => { void loadLocale(); }, []);
  useEffect(() => { if (Platform.OS === 'web') document.documentElement.lang = locale; }, [locale]);
  // React uses this key to give each signed-in account and device its own workspace and draft.
  const accountKey = session.account ? `${session.account.id}:${session.account.device_id}` : null;
  useEffect(() => {
    if (session.unlocked) setAuthRoute('welcome');
    if (session.unlocked && !session.recoveryCode) setOpenedAccount(accountKey);
    if (!session.account) setOpenedAccount(null);
  }, [accountKey, session.account, session.recoveryCode, session.unlocked]);
  function setTheme(value: ThemeName) {
    setThemeState(value);
    void saveTheme(value).catch(() => setThemeWarning(s.common.themeError));
  }
  const welcome = !session.account && authRoute === 'welcome';
  const authMode = session.account && authRoute !== 'recover' && authRoute !== 'backup' ? 'unlock' : authRoute === 'welcome' ? 'signin' : authRoute;

  return <SafeAreaProvider><ThemeContext.Provider value={{ name: theme, colors, setTheme }}>
    <View style={[local.backdrop, { backgroundColor: theme === 'light' ? '#E4EFF8' : '#081119' }]}>
      <View style={[local.app, { backgroundColor: colors.background }, desktop && { maxWidth: '100%', boxShadow: 'none' }]}>
        {session.loading || (!fontsLoaded && !fontError) ? <View style={local.loading}>
          <ActivityIndicator accessibilityLabel={s.common.checking} size="large" color={colors.primary} /><Copy muted>{s.common.checking}</Copy>
        </View> : session.account && session.unlocked && session.recoveryCode ? <SafeAreaView style={{ flex: 1 }}>
          <RecoveryCodeScreen code={session.recoveryCode} onDone={session.dismissRecovery} />
        </SafeAreaView> : <View style={{ flex: 1 }}>
          {session.account && (session.unlocked || openedAccount === accountKey) && <View
            pointerEvents={session.unlocked ? 'auto' : 'none'} accessibilityElementsHidden={!session.unlocked}
            importantForAccessibility={session.unlocked ? 'auto' : 'no-hide-descendants'} aria-hidden={!session.unlocked}
            style={{ flex: 1, display: session.unlocked ? 'flex' : 'none' }}>
            <PrivacyContext.Provider value={session.unlocked}>
              <Workspace key={accountKey} account={session.account} session={session} themeWarning={themeWarning}
                onReplaceRecovery={() => { setAuthRoute('backup'); session.lock(); }} />
            </PrivacyContext.Provider>
          </View>}
          {!session.unlocked && <SafeAreaView style={[StyleSheet.absoluteFill, { backgroundColor: welcome ? colors.hero : colors.surface }]}>
            <StatusBar style={welcome || theme === 'dark' ? 'light' : 'dark'} />
            <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={{ flex: 1 }}>
              {welcome ? <WelcomeScreen onStart={() => setAuthRoute('register')} onSignIn={() => setAuthRoute('signin')} />
                : <AuthScreen key={authMode} session={session} mode={authMode} onMode={setAuthRoute} onBack={() => setAuthRoute('welcome')} />}
            </KeyboardAvoidingView>
          </SafeAreaView>}
        </View>}
      </View>
    </View>
  </ThemeContext.Provider></SafeAreaProvider>;
}

// Keep the recipient draft above the individual screens so navigating to Wallet preserves it.
function Workspace({ account, session, themeWarning, onReplaceRecovery }: {
  account: Account; session: Session; themeWarning: string | null; onReplaceRecovery: () => void;
}) {
  const { desktop } = useLayout();
  // A checkout return opens Wallet so the customer can see the server's latest payment status.
  const [route, setRoute] = useState<Route>(() => Platform.OS === 'web'
    && new URLSearchParams(window.location.search).get('payment_return') === '1' ? { name: 'wallet' } : { name: 'home' });
  useEffect(() => {
    if (Platform.OS !== 'web') return;
    const url = new URL(window.location.href);
    if (url.searchParams.get('payment_return') === '1') {
      url.searchParams.delete('payment_return');
      window.history.replaceState(window.history.state, '', url);
    }
  }, []);
  const demo = useWallet(account, session.api, route.name === 'result' ? route.id : undefined);
  const [recipients, setRecipients] = useState<Recipient[]>([]);
  const [notice, setNotice] = useState<{ text: string; error: boolean } | null>(null);
  const [sheet, setSheet] = useState<Sheet | null>(null);
  const [receiptLoading, setReceiptLoading] = useState(false);
  const { colors, name: theme } = useTheme();
  const main = ['home', 'wallet', 'history', 'profile'].includes(route.name);
  const onBatch = (id: string) => { setNotice(null); setRoute({ name: 'result', id }); };
  const edit = (index?: number) => { setNotice(null); setRoute({ name: 'compose', edit: index }); };
  const fundDraft = () => { setNotice(null); setRoute({ name: 'wallet', fromRecharge: true }); };

  useEffect(() => {
    if (demo.recoveredBatch) { setRecipients([]); setRoute({ name: 'result', id: demo.recoveredBatch.id }); }
  }, [demo.recoveredBatch]);
  // A return from Wallet opened during a recharge takes the user back to that draft.
  const back = useCallback(() => {
    setNotice(null);
    if (route.name === 'review' || (route.name === 'wallet' && route.fromRecharge)) setRoute({ name: 'compose' });
    else if (route.name === 'result') setRoute({ name: 'history' });
    else setRoute({ name: 'home' });
  }, [route]);
  useEffect(() => {
    const listener = BackHandler.addEventListener('hardwareBackPress', () => {
      if (!session.unlocked) return false;
      if (sheet) { setSheet(null); return true; }
      if (demo.busy) return true;
      if (route.name === 'home') return false;
      back(); return true;
    });
    return () => listener.remove();
  }, [back, demo.busy, route.name, sheet, session.unlocked]);

  // Move to the result screen only after the server identifies the batch that was accepted.
  async function submit(pin: string, retry = false) {
    setNotice(null);
    try {
      const batch = retry ? await demo.retry(pin) : await demo.submit(recipients, pin);
      setRecipients([]); setRoute({ name: 'result', id: batch.id });
    } catch (error) { setNotice({ text: messageFor(error), error: true }); }
  }
  async function submitBiometrics() {
    setNotice(null);
    try {
      const batch = await demo.submitWithBiometrics(recipients);
      setRecipients([]); setRoute({ name: 'result', id: batch.id });
    } catch (error) { setNotice({ text: messageFor(error), error: true }); }
  }
  async function receipt(id: string) {
    setReceiptLoading(true);
    try { setSheet({ title: s.common.receipt, text: receiptText(await demo.receipt(id)) }); }
    catch (error) { setNotice({ text: messageFor(error), error: true }); }
    finally { setReceiptLoading(false); }
  }
  async function batchReceipt(batch: Batch) {
    setReceiptLoading(true);
    try {
      const receipts = await Promise.all(batch.items.filter((item) => item.status === 'successful').map((item) => demo.receipt(item.id)));
      setSheet({ title: s.common.receipts, text: receipts.map(receiptText).join('\n\n────────────────\n\n') });
    } catch (error) { setNotice({ text: messageFor(error), error: true }); }
    finally { setReceiptLoading(false); }
  }
  async function share() {
    if (!sheet) return;
    try {
      if (Platform.OS === 'web' && !navigator.share) {
        await Clipboard.setStringAsync(sheet.text); setNotice({ text: s.common.copied, error: false });
      } else await Share.share({ title: sheet.title, message: sheet.text });
      setSheet(null);
    } catch (error) {
      if (error instanceof Error && error.name === 'AbortError') return;
      setNotice({ text: s.common.shareError, error: false });
    }
  }

  const selectedBatch = route.name === 'result' ? demo.snapshot?.batches.find((batch) => batch.id === route.id) : null;
  const title = route.name === 'home' ? s.desktop.overview : route.name === 'compose' ? s.compose.title : route.name === 'review' ? s.review.title
    : route.name === 'history' ? s.history.title : route.name === 'profile' ? s.profile.title
      : route.name === 'wallet' ? s.funding.title : route.name === 'recovery' ? s.recovery.title
        : route.name === 'notifications' ? s.notifications.title : s.result.title;
  let screen;
  if (!demo.snapshot && route.name !== 'profile') screen = <Page>
    <Card style={{ paddingVertical: 35 }}>
      {demo.loading ? <><ActivityIndicator accessibilityLabel={s.common.loading} color={colors.primary} size="large" /><Copy style={{ textAlign: 'center' }}>{s.common.loading}</Copy></>
        : <><Heading title={s.common.connection} /><Copy muted>{demo.problem ?? s.common.connectionHint}</Copy>
          <Button label={s.common.retry} icon="refresh-outline" onPress={() => { void demo.refresh(); }} loading={demo.refreshing} /></>}
    </Card>
  </Page>;
  // Each route supplies a screen with its data and with callbacks for the actions it can take.
  else switch (route.name) {
    case 'home': screen = <HomeScreen demo={demo} account={account} onRecharge={() => edit()} onAddMoney={() => setRoute({ name: 'wallet' })}
      onHistory={() => setRoute({ name: 'history' })} onReceipts={() => setRoute({ name: 'history', receipts: true })}
      onProfile={() => setRoute({ name: 'profile' })} onNotifications={() => setRoute({ name: 'notifications' })} onBatch={onBatch} />; break;
    case 'compose': screen = <ComposeScreen key={`compose-${route.edit ?? 'new'}`} demo={demo} recipients={recipients} setRecipients={setRecipients}
      initialEdit={route.edit} onReview={() => setRoute({ name: 'review' })} onFund={fundDraft} />; break;
    case 'review': screen = <ReviewScreen demo={demo} recipients={recipients} onEdit={edit} onFund={fundDraft} onConfirm={submit} onBiometrics={submitBiometrics} />; break;
    case 'result': screen = selectedBatch ? <ResultScreen demo={demo} batch={selectedBatch}
      onReceipt={(id) => { void receipt(id); }} onBatchReceipt={() => { void batchReceipt(selectedBatch); }} onShare={(title, text) => setSheet({ title, text })}
      onHome={() => setRoute({ name: 'home' })} onHistory={() => setRoute({ name: 'history' })} />
      : <Page><Copy>{demo.problem ?? s.result.unavailable}</Copy><Button label={s.result.check} loading={demo.refreshing} onPress={() => { void demo.refresh(); }} /></Page>; break;
    case 'history': screen = <HistoryScreen key={route.receipts ? 'receipts' : 'history'} demo={demo} api={session.api} onBatch={onBatch} receiptsOnly={route.receipts} />; break;
    case 'profile': screen = <SettingsScreen session={session} onReplaceRecovery={onReplaceRecovery} />; break;
    case 'wallet': screen = <FundingScreen demo={demo} api={session.api} namespace={demo.namespace}
      accountEmail={account.email} onResumeDraft={route.fromRecharge ? () => edit() : undefined} />; break;
    case 'recovery': screen = <RecoveryScreen demo={demo} onRetry={(pin) => submit(pin, true)} />; break;
    case 'notifications': screen = <NotificationsScreen api={session.api} onBatch={onBatch} />; break;
  }

  return <SafeAreaView style={{ flex: 1, flexDirection: desktop ? 'row' : 'column', backgroundColor: colors.background }}>
    <StatusBar style={theme === 'dark' ? 'light' : 'dark'} />
    {desktop && <DesktopNavigation account={account} active={main ? route.name as NavigationDestination : route.name === 'result' ? 'history' : undefined}
      busy={demo.busy} onNavigate={(name) => { setNotice(null); setRoute({ name }); }} onRecharge={() => edit()} onLock={session.lock} />}
    <KeyboardAvoidingView behavior={Platform.OS === 'ios' ? 'padding' : undefined} style={{ flex: 1, minWidth: 0, backgroundColor: colors.background }}>
      {(desktop || route.name !== 'home') && <View style={[local.header, { backgroundColor: colors.surface }, desktop && local.desktopHeader, desktop && { borderBottomColor: colors.border }]}>
        {(!desktop || !main) && <IconButton label={s.common.back} name="arrow-back" onPress={back} disabled={demo.busy} />}
        <Copy accessibilityRole="header" style={{ fontSize: desktop ? 18 : 17, fontWeight: '700', flex: 1, textAlign: desktop ? 'left' : 'center', letterSpacing: -0.4 }}>{title}</Copy>
        {desktop && <IconButton label={s.home.notifications} name="notifications-outline" onPress={() => setRoute({ name: 'notifications' })} disabled={demo.busy} />}
        <IconButton label={s.common.refresh} name="refresh-outline" onPress={() => { void demo.refresh(); }} disabled={demo.refreshing || demo.busy} />
      </View>}
      {(!demo.online && demo.snapshot || notice || demo.pending || demo.storageWarning || session.storageWarning || themeWarning) && <View style={local.banners}>
        {!demo.online && demo.snapshot && <Notice tone="warning">{s.common.offline(dateTime(demo.snapshot.wallet.as_of))}</Notice>}
        {notice && <View style={[styles.row, { alignItems: 'flex-start', gap: 0 }]}><View style={{ flex: 1 }}><Notice tone={notice.error ? 'error' : 'info'}>{notice.text}</Notice></View>
          <IconButton label={s.common.dismiss} name="close" onPress={() => setNotice(null)} /></View>}
        {demo.pending && route.name !== 'recovery' && <Button label={s.common.previous} variant="secondary" icon="time-outline" disabled={demo.busy} onPress={() => setRoute({ name: 'recovery' })} />}
        {(demo.storageWarning || session.storageWarning || themeWarning) && <Notice tone="warning">{demo.storageWarning || session.storageWarning || themeWarning}</Notice>}
      </View>}
      {screen}
      {main && !desktop && <View accessibilityRole="tablist" accessibilityLabel={s.common.navigation}
        style={[local.navigation, { backgroundColor: colors.surface, borderColor: colors.border }]}>
        {([
          { name: 'home', label: s.common.home, icon: 'home-outline', selected: 'home' },
          { name: 'wallet', label: s.common.wallet, icon: 'wallet-outline', selected: 'wallet' },
          { name: 'history', label: s.common.history, icon: 'time-outline', selected: 'time' },
          { name: 'profile', label: s.common.profile, icon: 'person-outline', selected: 'person' },
        ] as const).map((tab) => <Pressable key={tab.name} accessibilityRole="tab" accessibilityLabel={tab.label} accessibilityState={{ selected: route.name === tab.name }}
          aria-selected={route.name === tab.name} onPress={() => { setNotice(null); setRoute({ name: tab.name }); }}
          style={({ pressed }) => [local.tab, { opacity: pressed ? 0.6 : 1 }]}>
          <View style={{ borderRadius: 16, paddingHorizontal: 14, paddingVertical: 3, backgroundColor: route.name === tab.name ? colors.primarySoft : 'transparent' }}>
            <Icon name={route.name === tab.name ? tab.selected : tab.icon} color={route.name === tab.name ? colors.primary : colors.muted} size={21} />
          </View>
          <Copy style={{ fontSize: 11, lineHeight: 16, fontWeight: route.name === tab.name ? '600' : '400', color: route.name === tab.name ? colors.primary : colors.muted }}>{tab.label}</Copy>
        </Pressable>)}
      </View>}
    </KeyboardAvoidingView>
    <Modal visible={session.unlocked && (sheet !== null || receiptLoading)} transparent animationType="fade" onRequestClose={() => setSheet(null)}>
      <View style={local.modalBackdrop}><View accessibilityViewIsModal style={[local.sheet, { backgroundColor: colors.surface }]}>
        {receiptLoading ? <><ActivityIndicator accessibilityLabel={s.common.receiptLoading} color={colors.primary} size="large" /><Copy>{s.common.receiptLoading}</Copy></>
          : sheet && <><View style={styles.row}><Copy accessibilityRole="header" style={{ fontSize: 19, fontWeight: '700', flex: 1 }}>{sheet.title}</Copy>
            <IconButton label={s.common.closePreview} name="close" onPress={() => setSheet(null)} /></View>
            <ScrollView style={{ flexShrink: 1 }}><Copy selectable style={{ lineHeight: 25, fontSize: 13 }}>{sheet.text}</Copy></ScrollView>
            <Button label={Platform.OS === 'web' && !navigator.share ? s.common.copy : s.common.share} icon="share-outline" onPress={() => { void share(); }} /></>}
      </View></View>
    </Modal>
  </SafeAreaView>;
}

const local = StyleSheet.create({
  backdrop: { flex: 1, alignItems: 'center' },
  app: { flex: 1, width: '100%', maxWidth: 640, overflow: 'hidden', boxShadow: Platform.OS === 'web' ? '0 0 75px rgba(16, 19, 45, 0.08)' : undefined },
  loading: { flex: 1, alignItems: 'center', justifyContent: 'center', gap: 18 },
  header: { paddingHorizontal: 13, paddingTop: 8, paddingBottom: 10, minHeight: 65, flexDirection: 'row', alignItems: 'center', gap: 4 },
  desktopHeader: { paddingHorizontal: 32, minHeight: 80, borderBottomWidth: 1, gap: 12 },
  banners: { paddingHorizontal: 22, paddingTop: 9, paddingBottom: 10, gap: 8 },
  navigation: { flexDirection: 'row', borderTopWidth: StyleSheet.hairlineWidth, paddingHorizontal: 16, paddingTop: 9, paddingBottom: 8 },
  tab: { flex: 1, gap: 4, alignItems: 'center', minHeight: 49, justifyContent: 'center' },
  modalBackdrop: { flex: 1, backgroundColor: '#0C1E29B3', padding: 22, alignItems: 'center', justifyContent: 'center' },
  sheet: { width: '100%', maxWidth: 430, maxHeight: '85%', padding: 22, borderRadius: 23, gap: 18 },
});
