import { useState } from 'react';
import { View } from 'react-native';
import { availableNetworks, localPhone, money, total } from '../domain';
import { strings as s } from '../strings';
import { useTheme } from '../theme';
import { AmountRow, Button, Card, Copy, Icon, IconButton, NetworkLabel, Notice, Page, PinInput, styles } from '../ui';
import type { Recipient } from '../types';
import type { WalletState } from '../useWallet';
import { Columns, useLayout } from '../layout';

// Recalculate the draft total against the latest available balance before enabling purchase confirmation.
export function ReviewScreen({ demo, recipients, onEdit, onFund, onConfirm, onBiometrics }: {
  demo: WalletState; recipients: Recipient[]; onEdit: (index?: number) => void; onConfirm: (pin: string) => Promise<void>;
  onBiometrics: () => Promise<void>; onFund: () => void;
}) {
  const { colors } = useTheme();
  const { desktop } = useLayout();
  const [pin, setPin] = useState('');
  const amount = total(recipients);
  const available = demo.snapshot!.wallet.available_minor;
  const shortfall = Math.max(0, amount - available);
  const config = demo.snapshot!.config;
  const networks = availableNetworks(config);
  const unavailable = recipients.find((recipient) => !networks.includes(recipient.network));
  const canConfirm = demo.canSubmit && recipients.length > 0 && !unavailable && shortfall === 0;
  const confirmation = <>
    {demo.canUseBiometrics && <Button label={s.review.biometric} icon="finger-print-outline" variant="secondary"
      onPress={() => { void onBiometrics(); }} loading={demo.busy} disabled={!canConfirm} />}
    <PinInput label={s.review.pin} value={pin} onChangeText={setPin} disabled={demo.busy} />
    <Button label={s.review.confirm} onPress={() => { const proof = pin; setPin(''); void onConfirm(proof); }} loading={demo.busy}
      disabled={!canConfirm || pin.length !== 6} />
  </>;
  return <Page contentStyle={{ gap: 17 }} footer={desktop ? undefined : confirmation}>
    <Columns testID="review-columns" secondary={
      <View style={[{ gap: 18 }, desktop && { padding: 24, borderRadius: 20, borderWidth: 1, borderColor: colors.border, backgroundColor: colors.surface }]}>
    <AmountRow label={s.review.total} value={money(amount)} strong />
    <View style={{ gap: 10 }}>
      <AmountRow label={s.review.available} value={money(available)} />
      {!shortfall && <AmountRow label={s.review.after} value={money(available - amount)} />}
    </View>
    {shortfall > 0 ? <Notice tone="error">{s.review.insufficient}</Notice> : <Notice>{s.review.hint}</Notice>}
    {shortfall > 0 && config.funding_available && <Button label={s.home.fund} onPress={onFund} variant="secondary" />}
    <View style={{ flexDirection: 'row', gap: 9, alignItems: 'flex-start' }}>
      <Icon name="shield-checkmark-outline" color={colors.primary} size={20} />
      <Copy muted style={[styles.small, { flex: 1 }]}>{s.review.secure}</Copy>
    </View>
        {desktop && confirmation}
      </View>
    }>

    {!networks.length ? <Notice tone="warning">{s.review.providerUnavailable}</Notice>
      : unavailable && <Notice tone="warning">{s.compose.changeNetwork(unavailable.name, unavailable.network)}</Notice>}
    <Card style={{ backgroundColor: colors.elevated, gap: 6, paddingVertical: 17 }}>
      <Copy accessibilityRole="header" style={{ fontSize: 18, fontWeight: '700' }}>{s.review.summary}</Copy>
      <Copy style={{ fontSize: 16 }}>{s.review.count(recipients.length)} · <Copy style={{ fontSize: 19, fontWeight: '700' }}>{money(amount)}</Copy></Copy>
      {demo.snapshot!.wallet.is_demo && <Copy muted style={{ fontSize: 11 }}>{s.common.testDisclosure}</Copy>}
    </Card>
    <View>
      {recipients.map((recipient, index) => <View key={recipient.phone_number} style={{ flexDirection: 'row', alignItems: 'center', gap: 8,
        paddingVertical: 14, borderBottomWidth: 1, borderBottomColor: colors.border }}>
        <View style={{ width: 31, height: 35, borderRadius: 12, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.elevated }}>
          <Icon name="phone-portrait-outline" size={19} />
        </View>
        <View style={{ flex: 1, gap: 3 }}>
          <Copy style={{ fontSize: 13, fontWeight: '500' }}>{localPhone(recipient.phone_number)}</Copy>
          <View style={{ flexDirection: 'row', gap: 7, alignItems: 'center' }}>
            <Copy muted style={{ fontSize: 11, flexShrink: 1 }} numberOfLines={1}>{recipient.name}</Copy><NetworkLabel network={recipient.network} />
          </View>
        </View>
        <Copy style={{ fontWeight: '700', fontSize: 13 }}>{money(recipient.amount_minor)}</Copy>
        <IconButton label={s.compose.edit(recipient.name)} name="create-outline" onPress={() => onEdit(index)} disabled={demo.busy} />
      </View>)}
    </View>
    </Columns>
  </Page>;
}
