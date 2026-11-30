import { strings as s } from './strings.ts';
import type { Batch, AppConfig, FundingIntent, HistoryEntry, Receipt, RecentRecipient, Recipient, Snapshot, Wallet } from './types.ts';

// Retain the server's error code so screens can decide whether a rejected request is safe to edit.
export class ApiError extends Error {
  readonly status: number;
  readonly code: string;
  readonly details: Record<string, unknown>;

  constructor(
    message: string,
    status: number,
    code: string,
    details: Record<string, unknown> = {},
  ) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.code = code;
    this.details = details;
  }
}

export class FundMeApi {
  readonly baseUrl: string;
  private readonly prefix: string;
  private readonly token: () => string | null;
  onUnauthorized?: () => void;

  constructor(baseUrl: string, options: { prefix?: string; token?: () => string | null } = {}) {
    this.baseUrl = baseUrl;
    this.prefix = options.prefix ?? '/v1';
    this.token = options.token ?? (() => null);
  }

  // Attach the current session, enforce a timeout and decode the JSON shared by all API routes.
  async request<T>(path: string, options: RequestInit = {}): Promise<T> {
    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), 12_000);
    try {
      const token = this.token();
      const response = await fetch(`${this.baseUrl}${this.prefix}${path}`, {
        ...options, signal: controller.signal, credentials: 'include',
        headers: { 'Content-Type': 'application/json', ...(token ? { Authorization: `Bearer ${token}` } : {}), ...options.headers },
      });
      const body = await response.json();
      if (!response.ok) {
        if (body.error?.code === 'authentication_required' && this.token() === token) this.onUnauthorized?.();
        throw new ApiError(
          s.errors[body.error?.code as keyof typeof s.errors] ?? s.clientErrors.unavailable,
          response.status, body.error?.code ?? 'service_unavailable', body.error?.details ?? {},
        );
      }
      return body as T;
    } catch (error) {
      if (error instanceof ApiError) throw error;
      throw new ApiError(s.clientErrors.connection, 0, 'connection_error');
    } finally {
      clearTimeout(timeout);
    }
  }

  // Start the four independent dashboard reads together to reduce the wait when opening Home.
  async snapshot(): Promise<Snapshot> {
    const [wallet, batches, recent, config] = await Promise.all([
      this.request<Wallet>('/wallet'), this.request<Batch[]>('/batches'),
      this.request<RecentRecipient[]>('/recent-numbers'), this.request<AppConfig>('/config'),
    ]);
    return { wallet, batches, recent, config };
  }

  createBatch(key: string, recipients: Recipient[], confirmation?: string): Promise<Batch> {
    return this.request('/batches', {
      method: 'POST', headers: { 'Idempotency-Key': key, ...(confirmation ? { 'X-Confirmation': confirmation } : {}) }, body: JSON.stringify({ recipients }),
    });
  }

  // Bind approval to the recipients and saved key before the client asks the server to spend money.
  async authorizeBatch(key: string, recipients: Recipient[], pin: string): Promise<string> {
    const result = await this.request<{ confirmation_token: string }>('/auth/confirm-batch', {
      method: 'POST', body: JSON.stringify({ idempotency_key: key, recipients, pin }),
    });
    return result.confirmation_token;
  }

  lookupBatch(key: string): Promise<Batch> {
    return this.request(`/batches/lookup?idempotency_key=${encodeURIComponent(key)}`);
  }

  batch(id: string): Promise<Batch> {
    return this.request(`/batches/${encodeURIComponent(id)}`);
  }

  history(filters: { query: string; status: string; network: string }, cursor?: string): Promise<{ items: Batch[]; next_cursor: string | null }> {
    const params = new URLSearchParams({ ...filters, limit: '20', ...(cursor ? { cursor } : {}) });
    return this.request(`/history?${params}`);
  }

  receipt(id: string): Promise<Receipt> {
    return this.request(`/recharges/${encodeURIComponent(id)}/receipt`);
  }

  // Sending the saved key again lets the server recognize the same deposit after a lost response.
  createFunding(key: string, amount_minor: number, email: string): Promise<FundingIntent> {
    return this.request('/funding', { method: 'POST', headers: { 'Idempotency-Key': key }, body: JSON.stringify({ amount_minor, email }) });
  }

  fundingByKey(key: string): Promise<FundingIntent> {
    return this.request(`/funding/lookup?idempotency_key=${encodeURIComponent(key)}`);
  }

  fundingHistory(cursor?: string): Promise<{ items: FundingIntent[]; next_cursor: string | null }> {
    return this.request(`/funding?limit=20${cursor ? `&cursor=${encodeURIComponent(cursor)}` : ''}`);
  }

  activity(filters: { query: string; status: string; network: string; kind: string }, cursor?: string): Promise<{ items: HistoryEntry[]; next_cursor: string | null }> {
    const params = new URLSearchParams({ ...filters, limit: '20', ...(cursor ? { cursor } : {}) });
    return this.request(`/activity?${params}`);
  }
}
