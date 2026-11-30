import { Pressable, ScrollView, View } from 'react-native';
import { Brand } from './artwork';
import { strings as s } from './strings';
import { brand, useTheme } from './theme';
import { Button, Copy, Icon, IconButton } from './ui';
import type { Account } from './types';

export type NavigationDestination = 'home' | 'wallet' | 'history' | 'profile';

// The sidebar shares the workspace's active route so switching layouts keeps the same destination.
export function DesktopNavigation({ account, active, onNavigate, onRecharge, onLock, busy }: {
  account: Account; active?: NavigationDestination; onNavigate: (route: NavigationDestination) => void;
  onRecharge: () => void; onLock: () => void; busy: boolean;
}) {
  const { colors } = useTheme();
  return <View testID="desktop-sidebar" style={{ width: 224, borderRightWidth: 1, borderRightColor: '#2B4B64', backgroundColor: brand.navy }}>
    <ScrollView contentContainerStyle={{ flexGrow: 1, paddingHorizontal: 20, paddingVertical: 30, gap: 30 }}>
      <View style={{ paddingHorizontal: 10, paddingTop: 5, paddingBottom: 8 }}><Brand size={32} light /></View>
      <Button label={s.desktop.newRecharge} icon="add" variant="accent" onPress={onRecharge} disabled={busy} />
      <View accessibilityRole="tablist" accessibilityLabel={s.common.navigation} style={{ gap: 8 }}>
        {([
          { name: 'home', label: s.common.home, icon: 'grid-outline' },
          { name: 'wallet', label: s.common.wallet, icon: 'wallet-outline' },
          { name: 'history', label: s.common.history, icon: 'time-outline' },
          { name: 'profile', label: s.common.profile, icon: 'person-outline' },
        ] as const).map((tab) => <Pressable key={tab.name} accessibilityRole="tab" accessibilityLabel={tab.label}
          accessibilityState={{ selected: active === tab.name, disabled: busy }} aria-selected={active === tab.name}
          disabled={busy} onPress={() => onNavigate(tab.name)}
          style={({ pressed }) => ({ flexDirection: 'row', alignItems: 'center', gap: 13, minHeight: 50, paddingHorizontal: 16,
            borderRadius: 13, backgroundColor: active === tab.name ? '#285471' : pressed ? '#203F59' : 'transparent', opacity: busy ? 0.5 : 1 })}>
          <Icon name={tab.icon} size={21} color={active === tab.name ? brand.ice : brand.onNavyMuted} />
          <Copy style={{ fontSize: 14, fontWeight: active === tab.name ? '600' : '500', color: active === tab.name ? brand.ice : brand.onNavyMuted }}>{tab.label}</Copy>
          {active === tab.name && <View style={{ width: 6, height: 6, borderRadius: 3, backgroundColor: brand.sky, marginLeft: 'auto' }} />}
        </Pressable>)}
      </View>
      <View style={{ marginTop: 'auto', gap: 22, paddingTop: 40 }}>
        <View style={{ flexDirection: 'row', alignItems: 'center', gap: 9, borderTopWidth: 1, borderTopColor: '#3D5D75', paddingTop: 20 }}>
          <View style={{ width: 37, height: 37, borderRadius: 12, backgroundColor: colors.primarySoft, alignItems: 'center', justifyContent: 'center' }}>
            <Copy style={{ color: colors.primary, fontWeight: '700' }}>{account.name.slice(0, 1).toUpperCase()}</Copy>
          </View>
          <View style={{ flex: 1, minWidth: 0, gap: 1 }}>
            <Copy numberOfLines={1} style={{ fontWeight: '600', fontSize: 13, color: brand.onNavy }}>{account.name.split(' ')[0]}</Copy>
            <Copy style={{ fontSize: 11, color: brand.onNavyMuted }}>{s.desktop.yourAccount}</Copy>
          </View>
          <IconButton color={brand.sky} label={s.desktop.lock} name="lock-closed-outline" onPress={onLock} disabled={busy} />
        </View>
      </View>
    </ScrollView>
  </View>;
}
