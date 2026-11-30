import { useEffect, useState } from 'react';
import { AppState, Platform, Pressable, RefreshControl, StyleSheet, View } from 'react-native';
import { LinearGradient } from 'expo-linear-gradient';
import { AirtimeArt, WalletLines } from '../artwork';
import { dateTime, localPhone, money, shortReference } from '../domain';
import { strings as s } from '../strings';
import { brand, useTheme } from '../theme';
import { Button, Card, Copy, Icon, Page, Status, styles } from '../ui';
import type { IconName } from '../ui';
import type { WalletState } from '../useWallet';
import type { Account, Batch } from '../types';
import { Columns, useLayout } from '../layout';

type HomeAction = { label: string; accessible: string; icon: IconName; onPress: () => void };

// Hide the displayed amount again when the app loses focus, even if the user previously revealed it.
export function useBalanceVisibility() {
  const [visible, setVisible] = useState(false);
  useEffect(() => {
    const hide = () => setVisible(false);
    const listener = AppState.addEventListener('change', hide);
    if (Platform.OS === 'web') {
      document.addEventListener('visibilitychange', hide);
      window.addEventListener('blur', hide);
    }
    return () => {
      listener.remove();
      if (Platform.OS === 'web') {
        document.removeEventListener('visibilitychange', hide);
        window.removeEventListener('blur', hide);
      }
    };
  }, []);
  return { visible, toggle: () => setVisible((value) => !value) };
}

// History and Home use the same row so the amount, status and link refer to the same batch.
export function BatchRow({ batch, onPress, showPeople = false }: {
  batch: Batch; onPress: () => void; showPeople?: boolean;
}) {
  const { colors } = useTheme();
  const failed = batch.status === 'failed';
  return <Pressable accessibilityRole="button" accessibilityHint={s.home.openBatch(shortReference(batch.id))}
    onPress={onPress} style={({ pressed }) => [local.batchRow, { borderColor: colors.border, opacity: pressed ? 0.65 : 1 }]}>
    <View style={[local.batchIcon, { backgroundColor: failed ? colors.dangerSoft : colors.primarySoft }]}>
      <Icon name="phone-portrait-outline" color={failed ? colors.danger : colors.primary} size={21} />
    </View>
    <View style={{ flex: 1, minWidth: 0, gap: 4 }}>
      <Copy style={{ fontWeight: '600', fontSize: 13 }} numberOfLines={1}>{s.home.airtime}</Copy>
      {showPeople && <Copy muted style={{ fontSize: 11 }} numberOfLines={1}>{batch.items.map((item) => item.name).join(', ')}</Copy>}
      <Copy muted style={{ fontSize: 12, lineHeight: 17 }}>{dateTime(batch.created_at)}</Copy>
    </View>
    <View style={{ alignItems: 'flex-end', gap: 5, maxWidth: '43%' }}>
      <Copy style={{ fontWeight: '700', fontSize: 13 }} numberOfLines={1} adjustsFontSizeToFit>
        {batch.status === 'successful' ? '− ' : ''}{money(batch.total_minor)}
      </Copy>
      <Status status={batch.status} />
    </View>
  </Pressable>;
}

export function HomeScreen({ demo, account, onRecharge, onAddMoney, onHistory, onReceipts, onProfile, onNotifications, onBatch }: {
  demo: WalletState; account: Account; onRecharge: () => void; onAddMoney: () => void;
  onHistory: () => void; onReceipts: () => void; onProfile: () => void;
  onNotifications: () => void; onBatch: (id: string) => void;
}) {
  const { colors } = useTheme();
  const { desktop, spacious } = useLayout();
  const balance = useBalanceVisibility();
  const snapshot = demo.snapshot!;
  const actions: HomeAction[] = [
    { label: s.home.recharge, accessible: s.home.rechargeAction, icon: 'phone-portrait-outline', onPress: onRecharge },
    { label: s.home.activity, accessible: s.home.historyAction, icon: 'time-outline', onPress: onHistory },
    { label: s.home.receipts, accessible: s.home.receiptsAction, icon: 'receipt-outline', onPress: onReceipts },
    { label: s.home.more, accessible: s.home.more, icon: 'ellipsis-horizontal', onPress: onProfile },
  ];
  return <Page contentStyle={{ gap: desktop ? 24 : 16 }}
    refreshControl={<RefreshControl refreshing={demo.refreshing} onRefresh={() => { void demo.refresh(); }} tintColor={colors.primary} />}>
    <View style={styles.row}>
      <View style={{ gap: 3, flex: 1 }}>
        <Copy muted style={styles.eyebrow}>{new Date(snapshot.wallet.as_of).toLocaleDateString(s.locale, { weekday: 'long', month: 'long', day: 'numeric' })}</Copy>
        <Copy accessibilityRole="header" style={{ fontSize: desktop ? 39 : 29, lineHeight: desktop ? 47 : 36,
          fontWeight: '700', letterSpacing: -1.6 }}>{s.home.greeting(account.name.split(' ')[0]!)}</Copy>
      </View>
      {!desktop && <Pressable accessibilityRole="button" accessibilityLabel={s.home.notifications} onPress={onNotifications}
        style={[styles.iconButton, { borderRadius: 22, backgroundColor: colors.surface, borderWidth: 1, borderColor: colors.border }]}>
        <Icon name="notifications-outline" size={21} />
      </Pressable>}
    </View>
    <Columns ratio={1.24} testID="desktop-overview-panels" secondary={
      <View testID="desktop-recharge-panel" style={[local.promo, { backgroundColor: colors.promo, minHeight: desktop ? 248 : 154, padding: desktop ? 25 : 18 }]}>
        <View pointerEvents="none" style={local.promoArt}><AirtimeArt width={spacious ? 215 : desktop ? 122 : 148} /></View>
        <View style={{ alignItems: 'flex-start', width: '65%', gap: 6 }}>
          <Copy accessibilityRole="header" style={{ fontSize: desktop ? 31 : 22, lineHeight: desktop ? 33 : 23,
            color: colors.promoText, fontWeight: '700', letterSpacing: -1 }}>{s.home.promoTitle}</Copy>
          {desktop && <Copy style={{ fontSize: 13, color: colors.promoMuted }}>{s.home.promoSubtitle}</Copy>}
          <View style={{ marginTop: 7 }}><Button label={s.home.promoAction} onPress={onRecharge} icon="arrow-forward" compact /></View>
        </View>
      </View>
    }>
      <LinearGradient testID="desktop-balance-panel" colors={brand.balanceGradient} start={{ x: 0, y: 0 }} end={{ x: 1, y: 0.85 }}
        style={[local.wallet, { minHeight: desktop ? 248 : 185, paddingHorizontal: desktop ? 27 : 20, paddingVertical: desktop ? 20 : 14 }]}>
        <View pointerEvents="none" style={StyleSheet.absoluteFill}><WalletLines /></View>
        <View style={[styles.row, { justifyContent: 'flex-start', gap: 3 }]}>
          <Icon name="wallet-outline" color={brand.onNavyMuted} size={17} />
          <Copy style={{ fontWeight: '500', fontSize: 14, color: brand.onNavyMuted }}>{s.home.balance}</Copy>
          <Pressable accessibilityRole="button" accessibilityLabel={balance.visible ? s.home.hide : s.home.show} onPress={balance.toggle} style={styles.iconButton}>
            <Icon name={balance.visible ? 'eye-outline' : 'eye-off-outline'} color={brand.onNavyMuted} size={17} />
          </Pressable>
        </View>
        <Copy testID="wallet-balance" numberOfLines={1} adjustsFontSizeToFit minimumFontScale={0.65}
          style={{ color: brand.onNavy, fontSize: desktop ? 46 : 32, lineHeight: desktop ? 53 : 42,
            fontWeight: '600', fontVariant: ['tabular-nums'], letterSpacing: balance.visible ? -1.6 : 4 }}>
          {balance.visible ? money(snapshot.wallet.available_minor) : '••••••'}
        </Copy>
        <View style={[styles.row, { flexWrap: 'wrap', paddingTop: desktop ? 17 : 9 }]}>
          <Button label={snapshot.config.funding_available && demo.online ? s.home.fund : s.funding.viewWallet} variant="accent"
            icon={snapshot.config.funding_available && demo.online ? 'add' : 'wallet-outline'} compact onPress={onAddMoney} />
          <Copy style={{ color: brand.ice, fontSize: 12, fontWeight: '600', backgroundColor: '#1B4261', borderRadius: 9, paddingHorizontal: 8 }}>
            {snapshot.wallet.is_demo ? s.common.testFunds : 'NGN'}
          </Copy>
        </View>
        {balance.visible && snapshot.wallet.reserved_minor > 0 && <Copy style={{ color: brand.onNavyMuted, marginTop: 6 }}>{s.home.reserved(money(snapshot.wallet.reserved_minor))}</Copy>}
      </LinearGradient>
    </Columns>
    <View style={{ flexDirection: 'row', borderWidth: 1, borderColor: colors.border, borderRadius: 20, backgroundColor: colors.surface,
      paddingHorizontal: desktop ? 8 : 3, paddingVertical: desktop ? 9 : 4 }}>
      {actions.map((action) => <Pressable key={action.accessible} accessibilityRole="button" accessibilityLabel={action.accessible} onPress={action.onPress}
        style={({ pressed }) => ({ flex: 1, minWidth: 0, flexDirection: spacious ? 'row' : 'column', alignItems: 'center',
          gap: spacious ? 12 : 4, paddingVertical: 9, paddingHorizontal: spacious ? 14 : 2, borderRadius: 14,
          backgroundColor: pressed ? colors.elevated : 'transparent' })}>
        <View style={[local.actionIcon, { backgroundColor: colors.primarySoft }]}><Icon name={action.icon} color={colors.primary} size={20} /></View>
        <Copy style={{ flexShrink: 1, fontSize: desktop ? 13 : 11, lineHeight: desktop ? 19 : 15, fontWeight: '600', textAlign: 'center' }}>{desktop ? action.accessible : action.label}</Copy>
      </Pressable>)}
    </View>
    <Columns ratio={1.5} secondary={desktop &&
      <Card style={{ padding: 24, flex: 1 }}>
        <Copy accessibilityRole="header" style={{ fontSize: 18, fontWeight: '700' }}>{s.compose.recent}</Copy>
        {snapshot.recent.length ? <>
          {snapshot.recent.slice(0, 4).map((person) => <View key={person.phone_number} style={[styles.row, { justifyContent: 'flex-start', paddingVertical: 6 }]}>
            <View style={{ height: 39, width: 39, borderRadius: 14, backgroundColor: colors.elevated, alignItems: 'center', justifyContent: 'center' }}>
              <Copy style={{ fontWeight: '600', color: colors.primary }}>{person.name.slice(0, 1).toUpperCase()}</Copy>
            </View>
            <View style={{ flex: 1, minWidth: 0, gap: 2 }}><Copy numberOfLines={1} style={{ fontWeight: '600', fontSize: 13 }}>{person.name}</Copy>
              <Copy muted style={{ fontSize: 12 }}>{localPhone(person.phone_number)}</Copy></View>
            <Copy muted style={{ fontSize: 11 }}>{person.network}</Copy>
          </View>)}
          <Copy muted style={{ fontSize: 12, paddingTop: 4 }}>{s.desktop.recentPeopleFooter}</Copy>
        </> : <View style={{ gap: 13, alignItems: 'center', justifyContent: 'center', flex: 1, paddingVertical: 28 }}>
          <View style={[local.actionIcon, { backgroundColor: colors.elevated }]}><Icon name="people-outline" color={colors.primary} /></View>
          <Copy muted style={{ textAlign: 'center', maxWidth: 250, fontSize: 13 }}>{s.desktop.recentPeopleHint}</Copy>
        </View>}
      </Card>
    }>
      <Card style={{ padding: 24, flex: 1 }}>
        <View style={styles.row}>
          <Copy accessibilityRole="header" style={{ fontSize: 18, fontWeight: '700' }}>{s.home.recent}</Copy>
          <Button label={s.home.seeAll} variant="quiet" compact onPress={onHistory} icon="arrow-forward" />
        </View>
        {snapshot.batches.length ? snapshot.batches.slice(0, 4).map((batch) => <BatchRow key={batch.id} batch={batch} showPeople onPress={() => onBatch(batch.id)} />)
          : <View style={{ gap: 10, paddingVertical: desktop ? 34 : 14, alignItems: 'center' }}>
            <Icon name="receipt-outline" color={colors.primary} size={32} />
            <Copy style={{ fontWeight: '600', textAlign: 'center' }}>{s.home.fresh}</Copy>
            <Copy muted style={{ textAlign: 'center', fontSize: 13 }}>{s.home.freshHint}</Copy>
          </View>}
      </Card>
    </Columns>
  </Page>;
}

const local = StyleSheet.create({
  wallet: { flex: 1, justifyContent: 'center', borderRadius: 23, overflow: 'hidden' },
  promo: { flex: 1, justifyContent: 'center', overflow: 'hidden', borderRadius: 23 },
  promoArt: { position: 'absolute', right: -5, bottom: -5 },
  actionIcon: { width: 38, height: 38, borderRadius: 13, alignItems: 'center', justifyContent: 'center' },
  batchRow: { flexDirection: 'row', alignItems: 'center', gap: 10, paddingVertical: 17, borderBottomWidth: StyleSheet.hairlineWidth },
  batchIcon: { width: 39, height: 39, borderRadius: 21, alignItems: 'center', justifyContent: 'center' },
});
