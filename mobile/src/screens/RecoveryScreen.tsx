import { useState } from 'react';
import { View } from 'react-native';
import { dateTime, localPhone, money, total } from '../domain';
import { strings as s } from '../strings';
import { AmountRow, Button, Card, Copy, Heading, Notice, Page, PinInput, styles } from '../ui';
import type { WalletState } from '../useWallet';

// Recover an interrupted airtime purchase using its saved request key and the user's approval to retry.
export function RecoveryScreen({ demo, onRetry }: { demo: WalletState; onRetry: (pin: string) => Promise<void> }) {
  const [pin, setPin] = useState('');
  const pending = demo.pending;
  if (!pending) return <Page maxWidth={860}><Heading title={s.recovery.checked} subtitle={s.recovery.checkedHint} /></Page>;
  return <Page maxWidth={860}>
    <Copy muted>{s.recovery.subtitle}</Copy>
    <Notice tone="warning">{s.recovery.notice}</Notice>
    <Card>
      <AmountRow label={s.recovery.total} value={money(total(pending.recipients))} strong />
      <Copy muted style={styles.small}>{dateTime(pending.created_at)}</Copy>
      {pending.recipients.map((recipient) => <View key={recipient.phone_number} style={styles.row}>
        <View style={{ flex: 1 }}><Copy style={{ fontWeight: '600' }}>{recipient.name}</Copy>
          <Copy muted style={styles.small}>{localPhone(recipient.phone_number)} · {recipient.network}</Copy></View>
        <Copy style={{ fontWeight: '700' }}>{money(recipient.amount_minor)}</Copy>
      </View>)}
    </Card>
    <Button label={s.recovery.check} icon="refresh-outline" onPress={() => { void demo.refresh(); }} loading={demo.refreshing} disabled={demo.busy} />
    <PinInput label={s.review.pin} value={pin} onChangeText={setPin} disabled={demo.busy} />
    <Button label={s.recovery.retry} variant="secondary" onPress={() => { const proof = pin; setPin(''); void onRetry(proof); }}
      loading={demo.busy} disabled={!demo.online || demo.refreshing || pin.length !== 6} />
    <Copy muted style={styles.small}>{s.recovery.hint}</Copy>
    <Copy muted selectable style={styles.small}>{s.result.referenceText(pending.key)}</Copy>
  </Page>;
}
