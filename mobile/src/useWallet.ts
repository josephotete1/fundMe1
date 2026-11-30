import { strings as s } from './strings.ts';
import { useCallback, useEffect, useRef, useState } from 'react';
import { AppState, Platform } from 'react-native';
import * as Crypto from 'expo-crypto';
import { ApiError, FundMeApi } from './api';
import { snapshotStore, submissionStore } from './storage';
import { SubmissionController } from './submission';
import { confirmWithBiometrics, deviceBiometricsAvailable } from './deviceConfirmation';
import type { Account, Batch, PendingSubmission, Recipient, Snapshot } from './types';
export { API_URL } from './environment';

export function messageFor(error: unknown): string {
  if (error instanceof ApiError && error.code === 'insufficient_funds') {
    return s.clientErrors.balance;
  }
  return error instanceof Error ? error.message : s.clientErrors.unknown;
}

function includeBatch(snapshot: Snapshot, batch: Batch): Snapshot {
  return { ...snapshot, batches: [batch, ...snapshot.batches.filter((item) => item.id !== batch.id)]
    .sort((a, b) => b.created_at.localeCompare(a.created_at)) };
}

// This hook connects the signed-in account, its cached snapshot and any interrupted purchase.
export function useWallet(account: Account, api: FundMeApi, activeBatchId?: string) {
  const namespace = `${api.baseUrl}:${account.id}:${account.device_id}`;
  const [cache] = useState(() => snapshotStore(namespace));
  const [controller] = useState(() => new SubmissionController(api, submissionStore(namespace), Crypto.randomUUID));
  const [snapshot, setSnapshot] = useState<Snapshot | null>(null);
  const [pending, setPending] = useState<PendingSubmission | null>(null);
  const [ready, setReady] = useState(false);
  const [loading, setLoading] = useState(true);
  const [refreshing, setRefreshing] = useState(false);
  const [busy, setBusy] = useState(false);
  const [online, setOnline] = useState(false);
  const [problem, setProblem] = useState<string | null>(null);
  const [storageWarning, setStorageWarning] = useState<string | null>(null);
  const [recoveredBatch, setRecoveredBatch] = useState<Batch | null>(null);
  const [biometricsReady, setBiometricsReady] = useState(false);
  const mounted = useRef(false);
  const initialized = useRef(false);
  const mutating = useRef(false);
  const refreshingTask = useRef<Promise<void> | null>(null);
  const appActive = useRef(true);
  const activeBatch = useRef(activeBatchId);
  activeBatch.current = activeBatchId;
  useEffect(() => {
    let active = true;
    void deviceBiometricsAvailable().then((available) => { if (active) setBiometricsReady(available); });
    return () => { active = false; };
  }, []);

  // Changes inside the submission controller need copying into React state before the screen redraws.
  const syncRecovery = useCallback(() => {
    if (!mounted.current) return;
    setPending(controller.pending);
    setStorageWarning(controller.storageWarning);
  }, [controller]);

  const refresh = useCallback(async (): Promise<void> => {
    if (!mounted.current || mutating.current) return;
    if (refreshingTask.current) return refreshingTask.current;
    const task = (async () => {
      setRefreshing(true);
      try {
        if (!initialized.current) {
          await controller.initialize();
          initialized.current = true;
          if (mounted.current) setReady(true);
        }
        // The open result page may show an older batch outside the snapshot's recent list.
        const [fresh, selected] = await Promise.all([api.snapshot(), activeBatch.current ? api.batch(activeBatch.current) : Promise.resolve(null)]);
        const recovered = await controller.recover();
        let next = recovered ? includeBatch(fresh, recovered) : fresh;
        if (selected) next = includeBatch(next, selected);
        if (!mounted.current) return;
        setSnapshot(next);
        setOnline(true);
        setProblem(null);
        if (recovered) setRecoveredBatch(recovered);
        try {
          await cache.save(next);
        } catch {
          controller.storageWarning = s.clientErrors.cache;
        }
      } catch (error) {
        if (mounted.current) {
          setOnline(false);
          setProblem(messageFor(error));
        }
      } finally {
        syncRecovery();
        if (mounted.current) { setRefreshing(false); setLoading(false); }
      }
    })();
    refreshingTask.current = task;
    try { await task; } finally { refreshingTask.current = null; }
  }, [api, cache, controller, syncRecovery]);

  useEffect(() => {
    let cancelled = false;
    if (activeBatchId) void api.batch(activeBatchId).then((batch) => {
      if (!cancelled) setSnapshot((current) => current ? includeBatch(current, batch) : current);
    }).catch((error: unknown) => { if (!cancelled) setProblem(messageFor(error)); });
    return () => { cancelled = true; };
  }, [activeBatchId, api]);

  useEffect(() => {
    mounted.current = true;
    void (async () => {
      const saved = await cache.load();
      if (!mounted.current) return;
      if (saved) { setSnapshot(saved); setLoading(false); }
      await refresh();
    })();
    const listener = AppState.addEventListener('change', (state) => {
      appActive.current = state === 'active';
      if (appActive.current) void refresh();
    });
    // Status reads also discover connectivity returning. They never send a batch or simulate it.
    const timer = setInterval(() => { if (appActive.current) void refresh(); }, 20_000);
    const onOnline = () => { void refresh(); };
    if (Platform.OS === 'web') window.addEventListener('online', onOnline);
    return () => {
      mounted.current = false;
      listener.remove();
      clearInterval(timer);
      if (Platform.OS === 'web') window.removeEventListener('online', onOnline);
    };
  }, [refresh]);

  // A successful submit or retry must refresh the wallet before the user can authorize another batch.
  const mutate = useCallback(async (operation: () => Promise<Batch>): Promise<Batch> => {
    if (mutating.current || refreshingTask.current) throw new Error(s.clientErrors.wait);
    mutating.current = true;
    setBusy(true);
    try {
      const batch = await operation();
      if (mounted.current) setSnapshot((current) => current ? includeBatch(current, batch) : current);
      return batch;
    } finally {
      // Until the authoritative wallet has refreshed, no new spending is enabled.
      mutating.current = false;
      syncRecovery();
      await refresh();
      if (mounted.current) setBusy(false);
    }
  }, [refresh, syncRecovery]);

  return {
    namespace,
    snapshot, pending, ready, loading, refreshing, busy, online, problem, storageWarning,
    recoveredBatch, refresh,
    canSubmit: ready && online && !busy && !refreshing && !pending && snapshot?.config.airtime_available !== false,
    canUseBiometrics: biometricsReady && account.biometrics_available && account.biometrics_enrolled === true,
    submit: (recipients: Recipient[], pin: string) => mutate(() => controller.submit(recipients,
      (record) => api.authorizeBatch(record.key, record.recipients, pin))),
    retry: (pin: string) => mutate(() => controller.retry(
      (record) => api.authorizeBatch(record.key, record.recipients, pin))),
    submitWithBiometrics: (recipients: Recipient[]) => mutate(() => controller.submit(recipients,
      (record) => confirmWithBiometrics(api, account, record.key, record.recipients))),
    receipt: (id: string) => api.receipt(id),
  };
}

export type WalletState = ReturnType<typeof useWallet>;
