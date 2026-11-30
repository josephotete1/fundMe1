import { strings as s } from './strings.ts';
import { ApiError } from './api.ts';
import type { Batch, PendingSubmission, Recipient } from './types.ts';

export interface SubmissionStore {
  load(): Promise<PendingSubmission | null>;
  save(value: PendingSubmission): Promise<void>;
  clear(): Promise<void>;
}

export interface SubmissionApi {
  createBatch(key: string, recipients: Recipient[], confirmation?: string): Promise<Batch>;
  lookupBatch(key: string): Promise<Batch>;
}

// These API responses confirm that the batch was rejected, so the saved attempt may be cleared.
const rejectedCodes = new Set([
  'invalid_request', 'invalid_idempotency_key', 'invalid_batch_size', 'duplicate_recipient',
  'invalid_name', 'invalid_amount', 'invalid_phone_number', 'invalid_network', 'insufficient_funds', 'wallet_under_review',
]);

/** Persist identity before dispatch. Recovery is always a read; retries require a user action. */
export class SubmissionController {
  pending: PendingSubmission | null = null;
  storageWarning: string | null = null;
  private initialized = false;
  private busy = false;
  private readonly api: SubmissionApi;
  private readonly store: SubmissionStore;
  private readonly createKey: () => string;

  constructor(
    api: SubmissionApi,
    store: SubmissionStore,
    createKey: () => string,
  ) {
    this.api = api;
    this.store = store;
    this.createKey = createKey;
  }

  async initialize(): Promise<void> {
    this.pending = await this.store.load();
    this.initialized = true;
  }

  private async exclusive<T>(operation: () => Promise<T>): Promise<T> {
    if (!this.initialized) throw new Error(s.clientErrors.recoveryReady);
    if (this.busy) throw new Error(s.clientErrors.busy);
    this.busy = true;
    try {
      return await operation();
    } finally {
      this.busy = false;
    }
  }

  private async clear(): Promise<void> {
    try {
      await this.store.clear();
      this.pending = null;
      this.storageWarning = null;
    } catch {
      // Keep the known identity until it can be cleared durably.
      this.storageWarning = s.clientErrors.recoveryUpdate;
    }
  }

  // A transport failure can happen after a commit. Keep the request identity for the next lookup.
  private async dispatch(confirmation?: string): Promise<Batch> {
    const pending = this.pending;
    if (!pending) throw new Error(s.clientErrors.noBatch);
    try {
      const batch = await this.api.createBatch(pending.key, pending.recipients, confirmation);
      await this.clear();
      return batch;
    } catch (error) {
      if (error instanceof ApiError && (
        ((error.status === 409 || error.status === 422) && rejectedCodes.has(error.code))
        || (error.status === 503 && ['airtime_unavailable', 'airtime_network_unavailable', 'restore_review_required'].includes(error.code))
        || (error.status === 403 && error.code === 'confirmation_required')
      )) {
        await this.clear();
      }
      throw error;
    }
  }

  async submit(recipients: Recipient[], authorize?: (record: PendingSubmission) => Promise<string>): Promise<Batch> {
    return this.exclusive(async () => {
      if (this.pending) throw new Error(s.clientErrors.previous);
      const record: PendingSubmission = {
        key: this.createKey(), recipients: recipients.map((item) => ({ ...item })),
        created_at: new Date().toISOString(),
      };
      try {
        await this.store.save(record);
      } catch {
        throw new Error(s.clientErrors.recoverySave);
      }
      this.pending = record;
      let confirmation: string | undefined;
      if (authorize) {
        try { confirmation = await authorize(record); }
        catch (error) {
          // This new request has not been dispatched; failed authorization cannot spend.
          await this.clear();
          throw error;
        }
      }
      return this.dispatch(confirmation);
    });
  }

  async recover(): Promise<Batch | null> {
    return this.exclusive(async () => {
      if (!this.pending) return null;
      try {
        const batch = await this.api.lookupBatch(this.pending.key);
        await this.clear();
        return batch;
      } catch (error) {
        // A 404 can race an in-flight original request; it does not authorize a new identity.
        if (error instanceof ApiError && error.status === 404 && error.code === 'batch_not_found') {
          return null;
        }
        throw error;
      }
    });
  }

  // An explicit retry asks for approval again and sends exactly the saved recipients and key.
  async retry(authorize?: (record: PendingSubmission) => Promise<string>): Promise<Batch> {
    return this.exclusive(async () => {
      if (!this.pending) throw new Error(s.clientErrors.noCheck);
      // Keep uncertain originals even if authorization of an explicit retry fails.
      const confirmation = authorize ? await authorize(this.pending) : undefined;
      return this.dispatch(confirmation);
    });
  }
}
