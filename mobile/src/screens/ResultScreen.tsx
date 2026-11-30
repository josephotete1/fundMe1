import { useState } from 'react';
import { ActivityIndicator, View } from 'react-native';
import * as Clipboard from 'expo-clipboard';
import { ProgressArt, SuccessArt } from '../artwork';
import { batchCounts, batchSummary, dateTime, localPhone, money, shortReference } from '../domain';
import { strings as s } from '../strings';
import { useTheme } from '../theme';
import { AmountRow, Button, Card, Copy, Icon, IconButton, Notice, Page, Status, styles } from '../ui';
import type { Batch } from '../types';
import type { WalletState } from '../useWallet';

// Read each recipient's outcome so a partially successful batch can show which top-ups were delivered.
export function ResultScreen({ demo, batch, onReceipt, onBatchReceipt, onShare, onHome, onHistory }: {
  demo: WalletState; batch: Batch;
  onReceipt: (id: string) => void; onBatchReceipt: () => void;
  onShare: (title: string, text: string) => void; onHome: () => void; onHistory: () => void;
}) {
  const { colors } = useTheme();
  const [copied, setCopied] = useState(false);
  const [copyError, setCopyError] = useState(false);
  const allPending = batch.status === 'pending';
  const success = batch.status === 'successful';
  const hasSuccess = batch.successful_minor > 0;
  const title = success ? s.result.success : batch.status === 'failed' ? s.result.failed : batch.is_final ? s.result.partial : s.result.processing;

  async function copyReference() {
    try { await Clipboard.setStringAsync(batch.id); setCopied(true); setCopyError(false); }
    catch { setCopyError(true); }
  }

  return <Page maxWidth={860} key={`${batch.id}:${batch.status}`} contentStyle={{ gap: 19, paddingTop: 19 }}>
    <View style={{ alignItems: 'center', gap: 16, paddingTop: allPending ? 26 : 0 }}>
      {batch.is_final ? <SuccessArt success={success} /> : <ProgressArt />}
      <View style={{ gap: 9, alignItems: 'center' }}>
        <Copy accessibilityRole="header" style={{ fontSize: 23, lineHeight: 31, fontWeight: '700', letterSpacing: -0.7, textAlign: 'center' }}>{title}</Copy>
        <Copy muted style={{ textAlign: 'center', maxWidth: 300, lineHeight: 22 }}>
          {success ? batch.is_demo ? s.result.testSuccess : s.result.successHint
            : batch.status === 'failed' ? s.result.failedHint : batch.is_final ? batchCounts(batch) : s.result.processingHint}
        </Copy>
      </View>
    </View>
    {!batch.is_final && <View style={{ gap: 19, paddingHorizontal: 17, paddingVertical: 16 }}>
      {[s.result.reserved, batch.is_demo ? s.result.testAwaiting : s.result.awaiting, s.result.confirming].map((step, index) => <View key={step} style={{ flexDirection: 'row', gap: 12, alignItems: 'center' }}>
        {index === 0 ? <Icon name="checkmark-circle" color={colors.primary} size={25} />
          : index === 1 ? <ActivityIndicator accessibilityLabel={step} size="small" color={colors.primary} style={{ width: 25 }} />
            : <Icon name="ellipse-outline" size={25} color={colors.muted} />}
        <Copy style={{ fontSize: 13 }}>{step}</Copy>
      </View>)}
    </View>}
    {(batch.is_final || !allPending) && <Card style={{ backgroundColor: success ? colors.primarySoft : colors.elevated, alignItems: success ? 'center' : undefined, gap: 14 }}>
      <View style={{ alignItems: 'center', gap: 2, alignSelf: 'stretch' }}>
        <Copy muted style={styles.small}>{s.result.reference}</Copy>
        <View style={[styles.row, { justifyContent: 'center', gap: 1 }]}>
          <Copy selectable style={{ fontWeight: '600', fontSize: 13 }}>FM-{shortReference(batch.id)}</Copy>
          <IconButton label={s.result.copyReference} name="copy-outline" onPress={() => { void copyReference(); }} />
        </View>
        {copied && <Copy style={{ color: colors.primary, fontSize: 11 }}>{s.result.copiedReference}</Copy>}
      </View>
      {success ? <View style={{ alignItems: 'center', gap: 5 }}>
        <Copy muted style={styles.small}>{s.result.total}</Copy><Copy style={{ fontWeight: '700', fontSize: 23 }}>{money(batch.total_minor)}</Copy>
      </View> : <>
        <AmountRow label={s.result.requested} value={money(batch.total_minor)} strong />
        <AmountRow label={s.result.charged} value={money(batch.successful_minor)} />
        <AmountRow label={s.result.released} value={money(batch.failed_minor)} />
        <AmountRow label={s.result.pending} value={money(batch.pending_minor)} />
      </>}
      {batch.is_demo && <Copy muted style={{ fontSize: 10 }}>{s.common.testDisclosure}</Copy>}
    </Card>}
    {copyError && <Notice>{s.common.shareError}</Notice>}
    {batch.is_final && <View style={{ gap: 12 }}>
      {hasSuccess && <Button label={s.result.viewReceipt} onPress={onBatchReceipt} disabled={!demo.online} />}
      <Button label={success ? s.result.shareReceipt : s.result.summary} variant="secondary" icon="share-outline"
        onPress={() => onShare(s.result.summaryTitle, batchSummary(batch))} />
      <Button label={s.result.home} variant="quiet" onPress={onHome} />
    </View>}
    {!allPending && <View style={{ gap: 10 }}>
      <Copy accessibilityRole="header" style={{ fontWeight: '700', fontSize: 16 }}>{s.result.results}</Copy>
      {batch.items.map((item) => <View key={item.id} style={{ paddingVertical: 14, borderBottomWidth: 1, borderBottomColor: colors.border, gap: 9 }}>
        <View style={styles.row}>
          <View style={{ flex: 1 }}><Copy style={{ fontWeight: '600' }}>{item.name}</Copy>
            <Copy muted style={styles.small}>{localPhone(item.phone_number)} · {item.network}</Copy></View>
          <Copy style={{ fontWeight: '700' }}>{money(item.amount_minor)}</Copy>
        </View>
        <View style={[styles.row, { flexWrap: 'wrap' }]}>
          <Status status={item.status} />
          {item.status === 'successful' ? <Button label={s.result.receiptFor(item.name)} variant="quiet" compact icon="receipt-outline" onPress={() => onReceipt(item.id)} disabled={!demo.online} />
            : <Copy muted style={styles.small}>{item.status === 'pending' ? s.result.remains : s.result.returned}</Copy>}
        </View>
      </View>)}
    </View>}
    {!batch.is_final && <>
      <Button label={s.result.check} icon="refresh-outline" variant="secondary" loading={demo.refreshing} disabled={demo.busy} onPress={() => { void demo.refresh(); }} />
      <Button label={s.result.history} variant="quiet" onPress={onHistory} />
    </>}
    <Copy muted selectable style={[styles.small, { textAlign: 'center', fontSize: 10 }]}>{s.result.referenceText(batch.id)}{'\n'}{dateTime(batch.created_at)}</Copy>
  </Page>;
}
