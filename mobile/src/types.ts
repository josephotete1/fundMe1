export const NETWORKS = ['MTN', 'AIRTEL', 'GLO', '9MOBILE'] as const;
export type Network = (typeof NETWORKS)[number];
export type ItemStatus = 'pending' | 'successful' | 'failed';
export type BatchStatus = ItemStatus | 'processing' | 'partial';

// Monetary amounts travel as integer kobo. A recipient carries the phone, network and amount for one top-up.
export interface Recipient {
  phone_number: string;
  name: string;
  network: Network;
  amount_minor: number;
}

export type RecentRecipient = Omit<Recipient, 'amount_minor'>;

export interface Recharge extends Recipient {
  id: string;
  status: ItemStatus;
  created_at: string;
  completed_at: string | null;
}

// A single submission groups several recharges. Each recipient can finish with its own outcome.
export interface Batch {
  id: string;
  currency: 'NGN';
  total_minor: number;
  created_at: string;
  status: BatchStatus;
  is_final: boolean;
  is_demo: boolean;
  items: Recharge[];
  successful_minor: number;
  failed_minor: number;
  pending_minor: number;
}

export interface Wallet {
  id: string;
  currency: 'NGN';
  balance_minor: number;
  reserved_minor: number;
  available_minor: number;
  as_of: string;
  is_demo: boolean;
}

export interface AppConfig {
  is_demo: boolean;
  currency: 'NGN';
  min_amount_minor: number;
  max_amount_minor: number;
  max_recipients: number;
  authentication_required?: boolean;
  funding_available?: boolean;
  funding_unavailable_reason?: 'worker_unavailable' | 'restore_review_required' | 'wallet_mode_mismatch' | 'funding_unavailable' | null;
  airtime_available?: boolean;
  available_networks?: Network[];
  push_available?: boolean;
  support_email?: string | null;
}

// The home screen reads these four API results together and can cache them as one view.
export interface Snapshot {
  wallet: Wallet;
  batches: Batch[];
  recent: RecentRecipient[];
  config: AppConfig;
}

export interface Receipt extends Recipient {
  reference: string;
  batch_reference: string;
  currency: 'NGN';
  status: 'successful';
  completed_at: string;
  is_demo: boolean;
}

// Keep the exact recipient list with the request key so an interrupted purchase can be recovered.
export interface PendingSubmission {
  key: string;
  recipients: Recipient[];
  created_at: string;
}

export type ThemeName = 'light' | 'dark';

export interface Account {
  id: string;
  name: string;
  phone_number: string;
  email?: string | null;
  device_id: string;
  is_test_wallet: boolean;
  biometrics_available: boolean;
  biometrics_enrolled?: boolean;
}

// A deposit can have a reference before checkout is ready. Crediting it requires server verification.
export interface FundingIntent {
  id: string;
  reference: string;
  amount_minor: number;
  currency: 'NGN';
  status: 'created' | 'pending' | 'credited' | 'review';
  checkout_url: string | null;
  created_at: string;
  credited_at: string | null;
}

export type HistoryEntry = { id: string; created_at: string } & (
  { kind: 'recharge'; batch: Batch } | { kind: 'deposit'; deposit: FundingIntent }
);
