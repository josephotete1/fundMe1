import { useEffect, useState } from 'react';
import type { ComponentProps, ReactNode } from 'react';
import {
  ActivityIndicator, AppState, Pressable, ScrollView, StyleSheet, Text, TextInput, View,
} from 'react-native';
import type { StyleProp, TextInputProps, TextStyle, ViewStyle } from 'react-native';
import Ionicons from '@expo/vector-icons/Ionicons';
import { LinearGradient } from 'expo-linear-gradient';
import { brand, font, useTheme } from './theme';
import { statusLabels } from './domain';
import type { BatchStatus } from './types';
import { useLayout } from './layout';

export type IconName = ComponentProps<typeof Ionicons>['name'];

export function Icon({ name, color, size = 22 }: { name: IconName; color?: string; size?: number }) {
  const { colors } = useTheme();
  return <Ionicons name={name} size={size} color={color ?? colors.text} accessible={false} aria-hidden />;
}

// Map text weight to a bundled font face and allow each screen to override its size or color.
export function Copy({ children, muted = false, style, ...rest }: {
  children: ReactNode; muted?: boolean; style?: StyleProp<TextStyle>;
} & Omit<ComponentProps<typeof Text>, 'style'>) {
  const { colors } = useTheme();
  const textStyle = StyleSheet.flatten(style);
  const weight = Number(textStyle?.fontWeight ?? 400);
  const family = weight >= 800 ? font.extra : weight >= 700 ? font.bold : weight >= 600 ? font.semibold : weight >= 500 ? font.medium : font.regular;
  const lineHeight = textStyle?.fontSize && textStyle.fontSize > 16 && textStyle.lineHeight === undefined
    ? Math.ceil(textStyle.fontSize * 1.3) : undefined;
  return <Text {...rest} style={[styles.copy, { color: muted ? colors.muted : colors.text }, lineHeight ? { lineHeight } : undefined, style,
    { fontFamily: family, fontWeight: 'normal' }]}>{children}</Text>;
}

export function Card({ children, style }: { children: ReactNode; style?: StyleProp<ViewStyle> }) {
  const { colors } = useTheme();
  return <View style={[styles.card, { backgroundColor: colors.surface, borderColor: colors.border }, style]}>{children}</View>;
}

// The same press target handles the label, busy indicator and disabled state across screens.
export function Button({ label, accessibilityLabel, onPress, variant = 'primary', icon, disabled, loading, compact, testID }: {
  label: string; onPress: () => void; variant?: 'primary' | 'secondary' | 'quiet' | 'danger' | 'accent';
  icon?: IconName; disabled?: boolean; loading?: boolean; compact?: boolean; testID?: string; accessibilityLabel?: string;
}) {
  const { colors } = useTheme();
  const backgroundColor = variant === 'accent' ? brand.sky : variant === 'secondary' ? colors.surface : variant === 'danger' ? colors.dangerSoft : 'transparent';
  const color = variant === 'accent' ? brand.navy : variant === 'primary' ? '#FFFFFF' : variant === 'danger' ? colors.danger : colors.primary;
  const content = <>
    {loading ? <ActivityIndicator accessibilityLabel={label} size="small" color={color} /> : icon && icon !== 'arrow-forward' && <Icon name={icon} color={color} size={19} />}
    <Copy style={[styles.buttonText, { color }, compact && { fontSize: 12 }]}>{label}</Copy>
    {!loading && icon === 'arrow-forward' && <Icon name={icon} color={color} size={18} />}
  </>;
  return (
    <Pressable accessibilityRole="button" accessibilityLabel={accessibilityLabel ?? label}
      accessibilityState={{ disabled: disabled || loading, busy: loading }} aria-busy={loading}
      testID={testID} onPress={onPress} disabled={disabled || loading}
      style={({ pressed }) => [{ borderRadius: compact ? 13 : 16, overflow: 'hidden', backgroundColor,
        borderWidth: variant === 'secondary' ? 1 : 0, borderColor: colors.border,
        opacity: disabled ? 0.42 : pressed ? 0.78 : 1, transform: [{ scale: pressed ? 0.985 : 1 }] }]}>
      {variant === 'primary' ? <LinearGradient colors={brand.actionGradient} start={{ x: 0, y: 0 }} end={{ x: 1, y: 1 }}
        style={[styles.button, compact && styles.compactButton]}>{content}</LinearGradient>
        : <View style={[styles.button, compact && styles.compactButton]}>{content}</View>}
    </Pressable>
  );
}

export function IconButton({ label, name, onPress, disabled, color }: {
  label: string; name: IconName; onPress: () => void; disabled?: boolean; color?: string;
}) {
  const { colors } = useTheme();
  return <Pressable accessibilityRole="button" accessibilityLabel={label} disabled={disabled}
    onPress={onPress} style={({ pressed }) => [styles.iconButton,
      { backgroundColor: pressed ? colors.elevated : 'transparent', opacity: disabled ? 0.4 : 1 }]}>
    <Icon name={name} color={color ?? colors.primary} size={21} />
  </Pressable>;
}

// Focus belongs to the text input. The surrounding border changes to show which field is active.
export function Field({ label, hint, leadingIcon, showLabel = true, suffix, ...props }: TextInputProps & {
  label: string; hint?: string; leadingIcon?: IconName; showLabel?: boolean; suffix?: ReactNode;
}) {
  const { colors } = useTheme();
  const [focused, setFocused] = useState(false);
  return <View style={styles.field}>
    {showLabel && <Copy style={styles.label}>{label}</Copy>}
    <View style={[styles.inputShell, { backgroundColor: colors.surface, borderColor: focused ? colors.primary : colors.border }]}>
      {leadingIcon && <Icon name={leadingIcon} color={focused ? colors.primary : colors.muted} size={20} />}
      <TextInput {...props} accessibilityLabel={label} placeholderTextColor={colors.muted}
        onFocus={(event) => { setFocused(true); props.onFocus?.(event); }}
        onBlur={(event) => { setFocused(false); props.onBlur?.(event); }}
        style={[styles.input, { color: colors.text }, props.style]} />
      {suffix}
    </View>
    {hint && <Copy muted style={styles.small}>{hint}</Copy>}
  </View>;
}

export function Chip({ label, selected, onPress, accessibilityLabel, disabled = false }: {
  label: string; selected?: boolean; onPress: () => void; accessibilityLabel?: string; disabled?: boolean;
}) {
  const { colors } = useTheme();
  return <Pressable onPress={onPress} disabled={disabled} accessibilityRole="button"
    accessibilityLabel={accessibilityLabel ?? label} accessibilityState={{ selected, disabled }}
    aria-pressed={selected}
    style={({ pressed }) => [styles.chip, {
      backgroundColor: selected ? colors.primary : colors.surface,
      borderColor: selected ? colors.primary : colors.border, opacity: disabled ? 0.4 : pressed ? 0.7 : 1,
    }]}>
    <Copy style={[styles.chipText, { color: selected ? colors.onPrimary : colors.text }]}>{label}</Copy>
  </Pressable>;
}

export function Status({ status }: { status: BatchStatus }) {
  const { colors } = useTheme();
  const color = status === 'successful' ? colors.success : status === 'failed' ? colors.danger : colors.warning;
  const backgroundColor = status === 'successful' ? colors.successSoft
    : status === 'failed' ? colors.dangerSoft : colors.warningSoft;
  return <View style={[styles.status, { backgroundColor }]}>
    <View style={[styles.statusDot, { backgroundColor: color }]} />
    <Copy style={[styles.small, { color, fontWeight: '700' }]}>{statusLabels[status]}</Copy>
  </View>;
}

export function Notice({ children, tone = 'info' }: { children: ReactNode; tone?: 'info' | 'warning' | 'error' }) {
  const { colors } = useTheme();
  const color = tone === 'error' ? colors.danger : tone === 'warning' ? colors.warning : colors.primary;
  const backgroundColor = tone === 'error' ? colors.dangerSoft : tone === 'warning' ? colors.warningSoft : colors.elevated;
  return <View accessibilityRole={tone === 'error' ? 'alert' : undefined} style={[styles.notice, { backgroundColor }]}>
    <Icon name={tone === 'error' ? 'alert-circle-outline' : tone === 'warning' ? 'time-outline' : 'information-circle-outline'} color={color} size={19} />
    <Copy style={{ flex: 1, fontSize: 13, lineHeight: 20, color }}>{children}</Copy>
  </View>;
}

export function Heading({ title, subtitle, eyebrow }: { title: string; subtitle?: string; eyebrow?: string }) {
  const { colors } = useTheme();
  return <View style={styles.heading}>
    {eyebrow && <Copy style={[styles.eyebrow, { color: colors.primary }]}>{eyebrow}</Copy>}
    <Copy accessibilityRole="header" style={styles.title}>{title}</Copy>
    {subtitle && <Copy muted style={{ lineHeight: 23 }}>{subtitle}</Copy>}
  </View>;
}

// Constrain the reading width and keep scrollable content separate from any fixed footer.
export function Page({ children, refreshControl, footer, contentStyle, maxWidth = 1280 }: {
  children: ReactNode; refreshControl?: ComponentProps<typeof ScrollView>['refreshControl'];
  footer?: ReactNode; contentStyle?: StyleProp<ViewStyle>; maxWidth?: number;
}) {
  const { colors } = useTheme();
  const { desktop } = useLayout();
  return <View style={{ flex: 1, minWidth: 0 }}><ScrollView style={{ flex: 1 }} contentContainerStyle={[styles.page,
    desktop && { paddingHorizontal: 32, paddingTop: 28, paddingBottom: 36, maxWidth, width: '100%', alignSelf: 'center', gap: 24 }, contentStyle]}
    keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag" refreshControl={refreshControl}>
    {children}
  </ScrollView>{footer && <View style={{ backgroundColor: colors.surface, borderTopWidth: 1,
    borderTopColor: colors.border, paddingHorizontal: desktop ? 32 : 22, paddingTop: 16, paddingBottom: 18 }}>
    <View style={{ width: '100%', maxWidth: desktop ? maxWidth - 64 : undefined, alignSelf: 'center', gap: 12 }}>{footer}</View>
  </View>}</View>;
}

// One text input receives the PIN while separate visual cells show how many digits were entered.
export function PinInput({ value, onChangeText, label = '6-digit PIN', disabled = false }: {
  value: string; onChangeText: (value: string) => void; label?: string; disabled?: boolean;
}) {
  const { colors } = useTheme();
  useEffect(() => {
    const listener = AppState.addEventListener('change', (state) => { if (state !== 'active') onChangeText(''); });
    return () => listener.remove();
  }, [onChangeText]);
  return <View style={{ gap: 8 }}>
    <Copy style={[styles.small, { textAlign: 'center' }]}>{label}</Copy>
    <TextInput accessibilityLabel={label} value={value} editable={!disabled} maxLength={6} secureTextEntry
      keyboardType="number-pad" autoComplete="off" textContentType="none"
      onChangeText={(text) => onChangeText(text.replace(/\D/g, '').slice(0, 6))}
      placeholder="• • • • • •" placeholderTextColor={colors.muted}
      style={{ backgroundColor: colors.elevated, color: colors.text, borderRadius: 14, padding: 14,
        minHeight: 54, fontFamily: font.semibold, fontSize: 22, letterSpacing: 12, textAlign: 'center' }} />
  </View>;
}

export function NetworkLabel({ network }: { network: string }) {
  const { colors, name } = useTheme();
  const color = network === 'MTN' ? name === 'dark' ? '#F9CB68' : '#956000'
    : network === 'AIRTEL' ? name === 'dark' ? '#FF98A8' : '#D32132'
      : network === 'GLO' ? colors.success : name === 'dark' ? '#CBD77E' : '#617232';
  return <Copy style={{ color, fontSize: 12, fontWeight: '600' }}>{network === 'AIRTEL' ? 'Airtel' : network === 'GLO' ? 'Glo' : network}</Copy>;
}

export function AmountRow({ label, value, strong = false, warning = false }: {
  label: string; value: string; strong?: boolean; warning?: boolean;
}) {
  const { colors } = useTheme();
  return <View style={styles.row}>
    <Copy muted={!strong} style={{ flex: 1 }}>{label}</Copy>
    <Copy style={{ fontWeight: strong ? '800' : '600', fontSize: strong ? 22 : 15,
      color: warning ? colors.danger : colors.text, fontVariant: ['tabular-nums'] }}>{value}</Copy>
  </View>;
}

export const styles = StyleSheet.create({
  page: { paddingHorizontal: 22, paddingTop: 16, paddingBottom: 28, gap: 20 },
  copy: { fontSize: 14, lineHeight: 21 },
  small: { fontSize: 12, lineHeight: 18 },
  label: { fontSize: 13, fontWeight: '600', lineHeight: 20 },
  eyebrow: { fontSize: 11, lineHeight: 18, fontWeight: '800', letterSpacing: 1.8, textTransform: 'uppercase' },
  title: { fontSize: 25, lineHeight: 33, letterSpacing: -0.8, fontWeight: '700' },
  heading: { gap: 8, paddingTop: 10 },
  card: { padding: 18, borderRadius: 18, borderWidth: 1, gap: 14 },
  row: { flexDirection: 'row', alignItems: 'center', gap: 12, justifyContent: 'space-between' },
  wrap: { flexDirection: 'row', flexWrap: 'wrap', gap: 8 },
  button: { minHeight: 51, borderRadius: 16, paddingVertical: 13, paddingHorizontal: 20,
    flexDirection: 'row', justifyContent: 'center', alignItems: 'center', gap: 9 },
  compactButton: { minHeight: 44, paddingHorizontal: 16, paddingVertical: 9 },
  buttonText: { fontSize: 15, lineHeight: 21, fontWeight: '600', flexShrink: 1, textAlign: 'center' },
  iconButton: { minWidth: 44, minHeight: 44, alignItems: 'center', justifyContent: 'center', borderRadius: 12 },
  field: { gap: 6 },
  inputShell: { borderWidth: 1, borderRadius: 16, minHeight: 52, paddingHorizontal: 15, flexDirection: 'row', alignItems: 'center', gap: 10 },
  input: { flex: 1, minWidth: 0, minHeight: 50, paddingVertical: 12, fontFamily: font.regular, fontSize: 14, lineHeight: 22, outlineWidth: 0 } as TextStyle,
  chip: { borderWidth: 1, borderRadius: 20, paddingHorizontal: 15, paddingVertical: 9, minHeight: 44, justifyContent: 'center' },
  chipText: { fontWeight: '600', fontSize: 12, lineHeight: 18 },
  status: { paddingHorizontal: 7, paddingVertical: 2, borderRadius: 8, flexDirection: 'row', alignItems: 'center', gap: 4, alignSelf: 'flex-start' },
  statusDot: { width: 5, height: 5, borderRadius: 5 },
  notice: { flexDirection: 'row', alignItems: 'flex-start', padding: 14, borderRadius: 12, gap: 9 },
});
