import { useState } from 'react';
import { ActivityIndicator, FlatList, RefreshControl, View } from 'react-native';
import type { FundMeApi } from '../api';
import { filterBatches } from '../domain';
import { strings as s } from '../strings';
import { useTheme } from '../theme';
import { Button, Chip, Copy, Field, Icon, IconButton, Notice, styles } from '../ui';
import { NETWORKS } from '../types';
import type { HistoryEntry, ItemStatus, Network } from '../types';
import type { WalletState } from '../useWallet';
import { BatchRow } from './HomeScreen';
import { useHistory } from '../useHistory';
import { DepositRow } from './FundingScreen';
import { useLayout } from '../layout';

export function HistoryScreen({ demo, api, onBatch, receiptsOnly = false }: { demo: WalletState; api: FundMeApi; onBatch: (id: string) => void; receiptsOnly?: boolean }) {
  const { colors } = useTheme();
  const { desktop } = useLayout();
  const [kind, setKind] = useState<'all' | 'deposits' | 'recharges'>(receiptsOnly ? 'recharges' : 'all');
  const [query, setQuery] = useState('');
  const [status, setStatus] = useState<ItemStatus | 'all'>(receiptsOnly ? 'successful' : 'all');
  const [network, setNetwork] = useState<Network | 'all'>('all');
  const [filters, setFilters] = useState(receiptsOnly);
  const [searching, setSearching] = useState(false);
  const history = useHistory(api, query, status, network, demo.online, kind, demo.namespace);
  const cached: HistoryEntry[] = (demo.snapshot?.batches ?? []).map((batch) => ({ id: batch.id, created_at: batch.created_at, kind: 'recharge', batch }));
  const source = demo.online ? history.items : [...history.items, ...cached.filter((item) => !history.items.some((old) => old.id === item.id))];
  // Online filtering happens on the server. While offline, apply the same selection to locally available entries.
  const matches = demo.online ? source : source.filter((item) => item.kind === 'recharge'
    ? kind !== 'deposits' && filterBatches([item.batch], query, status, network).length > 0
    : kind !== 'recharges' && network === 'all' && (!query || item.deposit.reference.toLowerCase().includes(query.toLowerCase()))
      && (status === 'all' || status === 'successful' && item.deposit.status === 'credited' || status === 'pending' && item.deposit.status !== 'credited'));
  const refresh = () => { history.refresh(); void demo.refresh(); };
  return <FlatList data={matches} keyExtractor={(item) => item.id} initialNumToRender={20} windowSize={7}
    keyboardShouldPersistTaps="handled" keyboardDismissMode="on-drag"
    contentContainerStyle={{ paddingHorizontal: desktop ? 32 : 22, paddingTop: desktop ? 28 : 16, paddingBottom: 28,
      maxWidth: desktop ? 1280 : undefined, width: '100%', alignSelf: 'center' }}
    refreshControl={<RefreshControl refreshing={demo.refreshing || history.loading && !history.items.length} onRefresh={refresh} tintColor={colors.primary} />}
    renderItem={({ item }) => item.kind === 'recharge' ? <BatchRow batch={item.batch} showPeople onPress={() => onBatch(item.id)} /> : <DepositRow intent={item.deposit} />}
    ListHeaderComponent={<View style={{ gap: 15 }}>
    <View style={[styles.row, { gap: 5, flexWrap: 'wrap' }]}>
      <View style={{ flexDirection: 'row', gap: 6 }}>
        {(['all', 'deposits', 'recharges'] as const).map((value) => <Chip key={value} label={s.history[value]} selected={kind === value} onPress={() => setKind(value)} />)}
      </View>
      {desktop ? <View style={{ width: '43%', minWidth: 260 }}><Field label={s.history.search} showLabel={false} placeholder={s.history.searchPlaceholder} value={query}
        onChangeText={setQuery} autoCapitalize="none" autoCorrect={false} leadingIcon="search-outline" /></View>
        : <IconButton label={s.history.search} name="search-outline" onPress={() => setSearching((value) => !value)} />}
    </View>
    {searching && !desktop && <Field label={s.history.search} placeholder={s.history.searchPlaceholder} value={query}
      onChangeText={setQuery} autoCapitalize="none" autoCorrect={false} leadingIcon="search-outline" hint={s.history.searchHint} />}
    <View style={{ alignSelf: 'flex-start', marginTop: -7 }}>
      <Button label={s.history.filters} variant="quiet" compact icon="options-outline" onPress={() => setFilters((value) => !value)} />
    </View>
    {filters && <View style={{ gap: 10 }}>
      <View style={styles.wrap}>
        {(['all', 'successful', 'pending', 'failed'] as const).map((value) => <Chip key={value} label={value === 'all' ? s.history.allResults : s.history[value]}
          selected={status === value} onPress={() => setStatus(value)} />)}
      </View>
      <View style={styles.wrap}>
        <Chip label={s.history.allNetworks} selected={network === 'all'} onPress={() => setNetwork('all')} />
        {NETWORKS.map((value) => <Chip key={value} label={value} selected={network === value} onPress={() => setNetwork(value)} />)}
      </View>
    </View>}
    {history.error && <Notice tone="warning">{history.error}</Notice>}
    </View>}
    ListEmptyComponent={history.loading ? <ActivityIndicator accessibilityLabel={s.history.loading} color={colors.primary} style={{ padding: 50 }} />
      : <View style={{ alignItems: 'center', paddingVertical: 60, gap: 12 }}>
        <View style={{ width: 66, height: 66, alignItems: 'center', justifyContent: 'center', backgroundColor: colors.elevated, borderRadius: 33 }}>
          <Icon name={kind === 'deposits' ? 'wallet-outline' : 'receipt-outline'} color={colors.muted} size={30} />
        </View>
        <Copy style={{ fontWeight: '600', fontSize: 17 }}>{kind === 'deposits' ? s.history.noDeposits : s.history.empty}</Copy>
        <Copy muted style={{ textAlign: 'center', fontSize: 13, maxWidth: 280 }}>{kind === 'deposits' ? s.history.noDepositsHint : s.history.emptyHint}</Copy>
      </View>}
    ListFooterComponent={<View style={{ paddingTop: 22, gap: 10 }}>
      {history.cursor && <Button label={s.history.loadMore} variant="secondary" loading={history.loading} disabled={!demo.online} onPress={() => { void history.more(); }} />}
      {history.error && <Button label={s.common.retry} variant="quiet" onPress={refresh} disabled={!demo.online} />}
      {!history.cursor && matches.length > 0 && !history.loading && <Copy muted style={[styles.small, { textAlign: 'center' }]}>{s.history.end}</Copy>}
    </View>}
  />;
}
