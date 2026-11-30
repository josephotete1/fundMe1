import { strings as s } from './strings.ts';
import AsyncStorage from '@react-native-async-storage/async-storage';
import { normalizePhone } from './domain';
import type { SubmissionStore } from './submission';
import { NETWORKS } from './types';
import type { PendingSubmission, Recipient, Snapshot, ThemeName } from './types';
import { clearProtected, readProtected, writeProtected } from './protectedStorage';

function isRecipient(value: unknown): value is Recipient {
  if (!value || typeof value !== 'object') return false;
  const item = value as Recipient;
  return typeof item.phone_number === 'string' && normalizePhone(item.phone_number) !== null
    && typeof item.name === 'string' && item.name.trim().length > 0
    && NETWORKS.includes(item.network) && Number.isSafeInteger(item.amount_minor)
    && item.amount_minor > 0;
}

// Restore the saved purchase only after its key, time and recipients pass the shape checks.
export function submissionStore(baseUrl: string): SubmissionStore {
  const key = `fundme:account:v2:${encodeURIComponent(baseUrl)}:submission`;
  return {
    async load() {
      try {
        const raw = await readProtected(key);
        if (!raw) return null;
        const record = JSON.parse(raw) as PendingSubmission;
        if (!/^[a-zA-Z0-9_-]{16,128}$/.test(record.key)
            || !Array.isArray(record.recipients) || !record.recipients.length
            || !record.recipients.every(isRecipient)
            || typeof record.created_at !== 'string') throw new Error('invalid record');
        return record;
      } catch {
        // Silently dropping this identity could turn an uncertain request into a duplicate.
        throw new Error(s.clientErrors.recoveryRead);
      }
    },
    async save(value) { await writeProtected(key, JSON.stringify(value)); },
    async clear() { await clearProtected(key); },
  };
}

// Cache the last server view per account and device for use during a connection interruption.
export function snapshotStore(baseUrl: string) {
  const key = `fundme:account:v2:${encodeURIComponent(baseUrl)}:snapshot`;
  return {
    async load(): Promise<Snapshot | null> {
      try {
        const raw = await readProtected(key);
        if (!raw) return null;
        const snapshot = JSON.parse(raw) as Snapshot;
        const age = Date.now() - new Date(snapshot.wallet?.as_of).getTime();
        if (!Number.isFinite(age) || age > 86_400_000 || age < -300_000) return null;
        if (typeof snapshot.wallet?.is_demo !== 'boolean' || typeof snapshot.config?.is_demo !== 'boolean'
            || !Number.isSafeInteger(snapshot.wallet.available_minor)
            || !Array.isArray(snapshot.batches) || !Array.isArray(snapshot.recent)
            || !snapshot.batches.every((batch) => typeof batch.id === 'string'
              && Array.isArray(batch.items) && batch.items.every(isRecipient))) return null;
        return snapshot;
      } catch {
        return null;
      }
    },
    async save(snapshot: Snapshot): Promise<void> {
      await writeProtected(key, JSON.stringify(snapshot));
    },
    async clear(): Promise<void> { await clearProtected(key); },
  };
}

export async function loadTheme(): Promise<ThemeName> {
  try {
    return await AsyncStorage.getItem('fundme:appearance') === 'dark' ? 'dark' : 'light';
  } catch {
    return 'light';
  }
}

export async function saveTheme(theme: ThemeName): Promise<void> {
  await AsyncStorage.setItem('fundme:appearance', theme);
}
