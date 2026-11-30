import { useEffect, useState } from 'react';
import { Modal, Pressable, ScrollView, StyleSheet, View } from 'react-native';
import { LinearGradient } from 'expo-linear-gradient';
import { ApiError } from '../api';
import { AirtimeArt, Brand, CornerWaves, WalletLines } from '../artwork';
import { localPhone, normalizePhone } from '../domain';
import type { AuthChannel, AuthMode, CodeChallenge, Session } from '../session';
import { strings as s } from '../strings';
import { brand, useTheme } from '../theme';
import { Button, Card, Copy, Field, Icon, IconButton, Notice, PinInput, styles } from '../ui';
import { messageFor } from '../useWallet';
import { useLayout } from '../layout';

export function WelcomeScreen({ onStart, onSignIn }: { onStart: () => void; onSignIn: () => void }) {
  const { desktop, spacious } = useLayout();
  return <LinearGradient colors={brand.welcomeGradient} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }} style={{ flex: 1 }}>
    <View pointerEvents="none" style={[StyleSheet.absoluteFill, { opacity: 0.42 }]}><WalletLines /></View>
    <ScrollView contentContainerStyle={{ flexGrow: 1, width: '100%', maxWidth: 1420, alignSelf: 'center',
      paddingHorizontal: desktop ? 58 : 26, paddingVertical: desktop ? 38 : 24, gap: desktop ? 44 : 22 }}>
      <View style={styles.row}>
        <Brand light size={desktop ? 40 : 31} />
        <Pressable accessibilityRole="button" accessibilityLabel={s.welcome.signin} onPress={onSignIn}
          style={({ pressed }) => ({ borderRadius: 24, minHeight: 44, paddingHorizontal: 18, flexDirection: 'row', gap: 8, alignItems: 'center',
            backgroundColor: pressed ? '#305B7C' : '#224560', borderColor: '#5C7E99', borderWidth: 1 })}>
          <Copy style={{ color: brand.ice, fontWeight: '600' }}>{s.welcome.signin}</Copy>
          <Icon name="arrow-forward" size={16} color={brand.sky} />
        </Pressable>
      </View>
      <View style={{ flexGrow: 1, flexDirection: desktop ? 'row-reverse' : 'column', alignItems: desktop ? 'center' : 'stretch',
        justifyContent: 'space-evenly', gap: desktop ? 50 : 15 }}>
        <View pointerEvents="none" style={{ alignItems: 'center', justifyContent: 'center', flex: desktop ? 1 : undefined, paddingVertical: desktop ? 50 : 12 }}>
          <View style={{ position: 'absolute', width: desktop ? 355 : 205, height: desktop ? 355 : 205, borderRadius: 240,
            backgroundColor: '#254D6F', borderWidth: 1, borderColor: '#466F90' }} />
          <View style={{ zIndex: 1 }}><AirtimeArt width={spacious ? 500 : desktop ? 370 : 274} /></View>
        </View>
        <View style={{ flex: desktop ? 1.04 : undefined, alignItems: 'flex-start', gap: desktop ? 22 : 12 }}>
          <Copy accessibilityRole="header" style={{ color: brand.onNavy, fontSize: spacious ? 78 : desktop ? 60 : 47,
            lineHeight: spacious ? 82 : desktop ? 64 : 51, fontWeight: '700', letterSpacing: desktop ? -3.6 : -2.4 }}>{s.welcome.title}</Copy>
          <Copy style={{ color: brand.onNavyMuted, fontSize: desktop ? 19 : 15, lineHeight: desktop ? 29 : 23, maxWidth: 440 }}>{s.desktop.welcomeDescription}</Copy>
          <View style={{ alignSelf: desktop ? 'flex-start' : 'stretch', marginTop: 12 }}>
            <Button label={s.welcome.start} onPress={onStart} icon="arrow-forward" variant="accent" />
          </View>
        </View>
      </View>
    </ScrollView>
  </LinearGradient>;
}

function AuthArtwork() {
  return <LinearGradient testID="desktop-auth-artwork" colors={brand.balanceGradient} style={{ width: '43%', maxWidth: 640 }}>
    <ScrollView contentContainerStyle={{ flexGrow: 1, padding: 44, gap: 32, justifyContent: 'space-between' }}>
      <View style={{ alignSelf: 'flex-start' }}><Brand light size={43} /></View>
      <View style={{ gap: 21 }}>
        <Copy style={{ color: '#FFFFFF', fontSize: 40, lineHeight: 49, fontWeight: '700', letterSpacing: -1.4 }}>{s.desktop.authTitle}</Copy>
        <Copy style={{ color: brand.onNavyMuted, lineHeight: 25, fontSize: 15, maxWidth: 370 }}>{s.desktop.authDescription}</Copy>
        <View pointerEvents="none" style={{ alignItems: 'center', paddingTop: 10 }}><AirtimeArt width={275} /></View>
      </View>
      <Copy style={{ color: brand.onNavyMuted, fontSize: 12 }}>{s.welcome.tagline}</Copy>
    </ScrollView>
  </LinearGradient>;
}

function Check({ checked, onPress, label }: { checked: boolean; onPress: () => void; label: string }) {
  const { colors } = useTheme();
  return <Pressable accessibilityRole="checkbox" accessibilityLabel={label} accessibilityState={{ checked }} aria-checked={checked}
    onPress={onPress} style={{ flexDirection: 'row', gap: 10, alignItems: 'center', minHeight: 44 }}>
    <View style={{ width: 21, height: 21, borderRadius: 5, borderWidth: checked ? 0 : 1.5,
      borderColor: colors.border, backgroundColor: checked ? colors.primary : colors.surface,
      alignItems: 'center', justifyContent: 'center' }}>
      {checked && <Icon name="checkmark" color={colors.onPrimary} size={17} />}
    </View>
    <Copy style={{ fontSize: 12, flexShrink: 1 }}>{label}</Copy>
  </Pressable>;
}

export function AuthScreen({ session, mode, onMode, onBack }: {
  session: Session; mode: AuthMode; onMode: (mode: AuthMode) => void; onBack: () => void;
}) {
  const { colors } = useTheme();
  const { desktop } = useLayout();
  const [phone, setPhone] = useState(session.account?.phone_number ?? '');
  const [email, setEmail] = useState(session.account?.email ?? '');
  const [channel, setChannel] = useState<AuthChannel>(session.account && !session.account.email
    && session.authOptions.channels.includes('sms') ? 'sms' : session.authOptions.default_channel);
  const [name, setName] = useState('');
  const [pin, setPin] = useState('');
  const [repeatPin, setRepeatPin] = useState('');
  const [code, setCode] = useState('');
  const [recovery, setRecovery] = useState('');
  const [challenge, setChallenge] = useState<CodeChallenge | null>(null);
  const [remember, setRemember] = useState(true);
  const [cooldown, setCooldown] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [replace, setReplace] = useState(false);
  const creating = mode === 'register' || mode === 'recover';
  const usingEmail = channel === 'email';
  const otherChannel = usingEmail ? 'sms' : 'email';
  const localDelivery = challenge?.delivery === 'terminal' || challenge?.delivery === 'test';

  useEffect(() => {
    if (!cooldown) return;
    const timer = setTimeout(() => setCooldown((value) => Math.max(0, value - 1)), 1000);
    return () => clearTimeout(timer);
  }, [cooldown]);

  async function request() {
    // Validate contact details before asking the server to create an expiring challenge.
    if (busy || mode === 'unlock') return;
    setError(null);
    if (usingEmail && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(email.trim())) { setError(s.auth.invalidEmail); return; }
    if ((!usingEmail || mode === 'register') && !normalizePhone(phone)) { setError(s.auth.invalidPhone); return; }
    if (mode === 'register' && !name.trim()) { setError(s.auth.invalidName); return; }
    setBusy(true);
    try {
      setChallenge(await session.requestCode({ phone: !usingEmail || mode === 'register' ? phone : '', email: usingEmail ? email.trim() : '', mode }));
      setCode(''); setCooldown(60);
    } catch (problem) { setError(messageFor(problem)); }
    finally { setBusy(false); }
  }

  async function confirm(replaceDevice = false) {
    // A remembered session uses the PIN. The other account flows also submit the challenge code.
    if (busy) return;
    setError(null);
    if (pin.length !== 6) { setError(s.auth.invalidPin); return; }
    if (creating && pin !== repeatPin) { setError(s.auth.pinMismatch); return; }
    if (mode !== 'unlock' && code.length !== 6) { setError(s.auth.invalidCode); return; }
    setBusy(true);
    try {
      if (mode === 'unlock') await session.unlock(pin);
      else if (challenge) await session.verify({ challenge: challenge.challenge_id, code, pin,
        name, recovery: recovery.replace(/[\s-]/g, '').toUpperCase(), remember, replaceDevice, rotateRecovery: mode === 'backup' });
      setPin(''); setRepeatPin(''); setReplace(false);
    } catch (problem) {
      if (problem instanceof ApiError && problem.code === 'device_replacement_required') setReplace(true);
      else { setError(messageFor(problem)); setReplace(false); }
    } finally { setBusy(false); }
  }

  // The current mode and whether a code has been requested determine the next instructions on screen.
  const title = mode === 'unlock' ? s.auth.unlock(session.account!.name.split(' ')[0]!)
    : challenge ? localDelivery ? s.auth.verifyLocal : usingEmail ? s.auth.verifyEmail : s.auth.verify : s.auth[mode];
  const subtitle = mode === 'unlock' ? s.auth.unlockSubtitle
    : localDelivery ? challenge.delivery === 'terminal' ? s.auth.terminal : s.auth.testCode
    : challenge ? usingEmail && mode !== 'register' ? s.auth.emailSigninSubtitle(email.trim())
      : s.auth.verifySubtitle(usingEmail ? email.trim() : localPhone(phone)) : s.auth[`${mode}Subtitle`];

  return <View style={{ flex: 1, flexDirection: desktop ? 'row' : 'column', backgroundColor: colors.surface }}>
    {desktop && <AuthArtwork />}
    <View style={{ flex: 1, minWidth: 0 }}>
    {!desktop && <View pointerEvents="none" style={local.waves}><CornerWaves /></View>}
    <ScrollView keyboardShouldPersistTaps="handled" contentContainerStyle={[local.auth, desktop && local.desktopAuth]}>
      <View style={{ alignSelf: 'flex-start', marginLeft: -10 }}>
        {mode !== 'unlock' && <IconButton label={s.common.back} name="arrow-back" onPress={onBack} disabled={busy} />}
      </View>
      {!desktop && <View style={{ alignItems: 'center', marginTop: mode === 'unlock' ? 32 : 0, marginBottom: 9 }}><Brand size={51} /></View>}
      <View style={{ gap: 7, alignItems: 'center', marginBottom: 10 }}>
        <Copy accessibilityRole="header" style={{ fontSize: desktop ? 29 : 24, lineHeight: desktop ? 38 : 32, fontWeight: '700', textAlign: 'center', letterSpacing: -0.8 }}>{title}</Copy>
        <Copy muted style={{ textAlign: 'center', maxWidth: 300 }}>{subtitle}</Copy>
      </View>
      {mode !== 'unlock' && !challenge && <>
        {mode === 'register' && <Field label={s.auth.name} placeholder={s.auth.namePlaceholder} leadingIcon="person-outline"
          autoCapitalize="words" textContentType="name" autoComplete="name" maxLength={80} value={name} onChangeText={setName} editable={!busy} />}
        {usingEmail && <Field label={s.auth.email} placeholder={s.auth.emailPlaceholder} leadingIcon="mail-outline"
          keyboardType="email-address" textContentType="emailAddress" autoComplete="email" autoCapitalize="none" autoCorrect={false}
          maxLength={254} value={email} onChangeText={setEmail} editable={!busy} onSubmitEditing={() => { if (mode !== 'register') void request(); }} />}
        {(!usingEmail || mode === 'register') && <Field label={s.auth.phone} placeholder={s.auth.phonePlaceholder} leadingIcon="phone-portrait-outline"
          keyboardType="phone-pad" textContentType="telephoneNumber" autoComplete="tel" maxLength={30}
          value={phone} onChangeText={setPhone} editable={!busy} onSubmitEditing={() => { void request(); }} />}
        {usingEmail && mode === 'register' && <Copy muted style={styles.small}>{s.auth.emailRegistrationHint}</Copy>}
        {session.authOptions.channels.includes(otherChannel) && <Button label={usingEmail ? s.auth.usePhone : s.auth.useEmail}
          variant="quiet" compact disabled={busy} onPress={() => { setChannel(otherChannel); setError(null); }} />}
        {mode === 'recover' && <Notice>{s.auth.recoveryHint}</Notice>}
        {mode === 'backup' && <Notice>{s.auth.backupHint}</Notice>}
      </>}
      {challenge && <>
        {challenge.delivery === 'email' && <Copy muted style={styles.small}>{s.auth.emailCodeHint}</Copy>}
        <Field label={s.auth.code} placeholder={s.auth.codePlaceholder} leadingIcon={usingEmail ? 'mail-outline' : 'chatbubble-ellipses-outline'}
          keyboardType="number-pad" textContentType="oneTimeCode" autoComplete={usingEmail ? 'one-time-code' : 'sms-otp'} maxLength={6}
          value={code} editable={!busy} onChangeText={(value) => setCode(value.replace(/\D/g, ''))} />
        {mode === 'recover' && <Field label={s.auth.recovery} placeholder={s.auth.recoveryPlaceholder}
          value={recovery} onChangeText={setRecovery} autoCapitalize="characters" autoCorrect={false} maxLength={64} />}
      </>}
      {(challenge || mode === 'unlock') && <>
        <PinInput label={creating ? s.auth.newPin : s.auth.pin} value={pin} onChangeText={setPin} disabled={busy} />
        {creating && <PinInput label={s.auth.confirmPin} value={repeatPin} onChangeText={setRepeatPin} disabled={busy} />}
        {mode === 'register' && <Copy muted style={[styles.small, { textAlign: 'center' }]}>{s.auth.pinHint}</Copy>}
      </>}
      {mode === 'signin' && <View style={[styles.row, { gap: 0, flexWrap: 'wrap' }]}>
        <Check checked={remember} onPress={() => setRemember((value) => !value)} label={s.auth.remember} />
        <Button label={s.auth.forgot} onPress={() => onMode('recover')} variant="quiet" compact disabled={busy} />
      </View>}
      {error && <Notice tone="error">{error}</Notice>}
      <Button label={mode === 'unlock' ? s.auth.unlockAction : challenge
        ? mode === 'register' ? s.auth.create : mode === 'recover' ? s.auth.recoverAction : mode === 'backup' ? s.auth.backupAction : s.auth.signInAction : s.auth.request}
        onPress={() => { void (challenge || mode === 'unlock' ? confirm() : request()); }} loading={busy} />
      {challenge && <View style={{ gap: 0 }}>
        <Button label={cooldown ? s.auth.resendIn(cooldown) : s.auth.resend} variant="quiet" compact
          disabled={busy || cooldown > 0} onPress={() => { void request(); }} />
        <Button label={usingEmail ? s.auth.changeEmail : s.auth.changePhone} variant="quiet" compact disabled={busy}
          onPress={() => { setChallenge(null); setError(null); setCode(''); }} />
      </View>}
      {mode === 'unlock' ? <>
        <Button label={s.auth.forgot} onPress={() => onMode('recover')} variant="quiet" disabled={busy} />
        <Button label={s.auth.signout} variant="quiet" compact onPress={() => {
          setBusy(true); void session.logout().catch((problem: unknown) => setError(messageFor(problem))).finally(() => setBusy(false));
        }} disabled={busy} />
      </> : mode === 'backup' ? <Button label={s.common.cancel} variant="quiet" disabled={busy} onPress={onBack} />
        : <View style={{ alignItems: 'center', paddingTop: 16, gap: 3 }}>
        <Copy muted style={styles.small}>{mode === 'signin' ? s.auth.noAccount : s.auth.haveAccount}</Copy>
        <Button label={mode === 'signin' ? s.auth.signupLink : s.auth.signInAction} compact variant="quiet"
          disabled={busy} onPress={() => onMode(mode === 'signin' ? 'register' : 'signin')} />
        {mode === 'signin' && <Button label={s.auth.backupLink} variant="quiet" compact disabled={busy} onPress={() => onMode('backup')} />}
      </View>}
      <Copy muted style={[styles.small, { textAlign: 'center', marginTop: desktop ? 24 : 'auto', paddingTop: 8 }]}>{s.auth.deviceOnly}</Copy>
    </ScrollView>
    </View>
    <Modal visible={replace} transparent animationType="fade" onRequestClose={() => { if (!busy) setReplace(false); }}>
      <View style={local.scrim}><Card style={{ maxWidth: 400, width: '100%', padding: 24 }}>
        <Icon name="phone-portrait-outline" size={30} color={colors.primary} />
        <Copy accessibilityRole="header" style={{ fontSize: 22, lineHeight: 29, fontWeight: '700' }}>{s.auth.replaceTitle}</Copy>
        <Copy muted>{s.auth.replaceBody}</Copy>
        <Button label={s.auth.replace} loading={busy} onPress={() => { void confirm(true); }} />
        <Button label={s.common.cancel} variant="quiet" disabled={busy} onPress={() => setReplace(false)} />
      </Card></View>
    </Modal>
  </View>;
}

// Require acknowledgement before dismissing the recovery code returned by registration.
export function RecoveryCodeScreen({ code, onDone }: { code: string; onDone: () => void }) {
  const { colors } = useTheme();
  const { desktop } = useLayout();
  const [saved, setSaved] = useState(false);
  return <ScrollView contentContainerStyle={[local.auth, { justifyContent: 'center', flexGrow: 1, gap: 22 }, desktop && { width: '100%', maxWidth: 580, alignSelf: 'center', paddingVertical: 48 }]}>
    <View style={{ alignItems: 'center' }}><Icon name="key-outline" size={46} color={colors.primary} /></View>
    <Copy accessibilityRole="header" style={{ textAlign: 'center', fontSize: 25, lineHeight: 32, fontWeight: '700' }}>{s.auth.recoveryTitle}</Copy>
    <Copy muted style={{ textAlign: 'center' }}>{s.auth.recoveryDescription}</Copy>
    <Card style={{ backgroundColor: colors.primarySoft }}><Copy selectable testID="recovery-code"
      style={{ textAlign: 'center', fontWeight: '700', letterSpacing: 2, lineHeight: 30 }}>{code.match(/.{1,4}/g)?.join(' ')}</Copy></Card>
    <Notice>{s.auth.recoveryOnce}</Notice>
    <Check checked={saved} onPress={() => setSaved((value) => !value)} label={s.auth.recoverySaved} />
    <Button label={s.auth.recoveryContinue} onPress={onDone} disabled={!saved} />
  </ScrollView>;
}

const local = StyleSheet.create({
  waves: { position: 'absolute', top: 0, right: 0, width: '100%' },
  auth: { flexGrow: 1, paddingHorizontal: 25, paddingTop: 14, paddingBottom: 25, gap: 14 },
  desktopAuth: { width: '100%', maxWidth: 470, alignSelf: 'center', justifyContent: 'center', paddingVertical: 40, gap: 17 },
  scrim: { flex: 1, padding: 24, backgroundColor: '#071A27AA', justifyContent: 'center', alignItems: 'center' },
});
