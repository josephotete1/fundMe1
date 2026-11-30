import { useCallback, useEffect, useRef, useState } from 'react';
import type { FundMeApi } from './api';
import type { HistoryEntry, ItemStatus, Network } from './types';
import { messageFor } from './useWallet';
import { readProtected, writeProtected } from './protectedStorage';

export function useHistory(api: FundMeApi, query: string, status: ItemStatus | 'all', network: Network | 'all', online: boolean, kind: 'all' | 'deposits' | 'recharges', namespace: string) {
  const [items, setItems] = useState<HistoryEntry[]>([]);
  const [cursor, setCursor] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [refreshKey, setRefreshKey] = useState(0);
  const generation = useRef(0);
  const busy = useRef(false);
  const currentItems = useRef<HistoryEntry[]>([]);
  const cacheKey = `fundme:timeline:${namespace}`;
  // Store the general timeline so an offline view can apply several different filters to it.
  const cachePage = useCallback((entries: HistoryEntry[]) => {
    if (kind === 'all' && !query && status === 'all' && network === 'all') {
      void writeProtected(cacheKey, JSON.stringify({ items: entries.slice(0, 200), saved_at: Date.now() })).catch(() => {});
    }
  }, [cacheKey, kind, query, status, network]);
  useEffect(() => {
    let active = true;
    if (!online) void readProtected(cacheKey).then((raw) => {
      if (!raw || !active) return;
      const saved = JSON.parse(raw) as { items: HistoryEntry[]; saved_at: number };
      if (Date.now() - saved.saved_at < 86_400_000 && Array.isArray(saved.items)
          && saved.items.every((item) => typeof item.id === 'string' && (item.kind === 'deposit' || item.kind === 'recharge')))
        setItems(saved.items);
    }).catch(() => { /* Offline history is optional; failures never authorize a payment. */ });
    return () => { active = false; };
  }, [online, cacheKey]);
  useEffect(() => {
    const version = ++generation.current;
    busy.current = false;
    if (!online) { setLoading(false); setCursor(null); return; }
    setLoading(true); setError(null); setCursor(null); setItems([]);
    const timer = setTimeout(() => {
      busy.current = true;
      void api.activity({ query, status, network, kind }).then((page) => {
        if (generation.current === version) {
          currentItems.current = page.items; setItems(page.items); setCursor(page.next_cursor);
          cachePage(page.items);
        }
      }).catch((problem: unknown) => { if (generation.current === version) setError(messageFor(problem)); })
        .finally(() => { if (generation.current === version) { setLoading(false); busy.current = false; } });
    }, query ? 250 : 0);
    return () => { clearTimeout(timer); generation.current += 1; };
  }, [api, query, status, network, online, kind, refreshKey, cachePage]);

  // The next cursor comes from the server. Append its results only to the filter selection that requested them.
  const more = useCallback(async () => {
    if (!cursor || !online || busy.current) return;
    busy.current = true; setLoading(true); setError(null);
    const version = generation.current;
    try {
      const page = await api.activity({ query, status, network, kind }, cursor);
      if (generation.current !== version) return;
      const previous = currentItems.current;
      const combined = [...previous, ...page.items.filter((item) => !previous.some((old) => old.id === item.id))];
      currentItems.current = combined; setItems(combined); cachePage(combined);
      setCursor(page.next_cursor);
    } catch (problem) { if (generation.current === version) setError(messageFor(problem)); }
    finally { if (generation.current === version) { busy.current = false; setLoading(false); } }
  }, [api, cursor, network, online, query, status, kind, cachePage]);

  return { items, cursor, loading, error, more, refresh: () => setRefreshKey((value) => value + 1) };
}
