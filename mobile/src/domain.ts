import { strings as s } from './strings.ts';
import { NETWORKS } from './types.ts';
import type {
  Batch, BatchStatus, AppConfig, ItemStatus, Network, Receipt, Recipient,
} from './types.ts';

const currencies = new Map<string, Intl.NumberFormat>();

// Convert stored kobo to naira only for display and format separators using the selected language.
export function money(minor: number): string {
  if (!currencies.has(s.locale)) currencies.set(s.locale, new Intl.NumberFormat(s.locale, {
    style: 'currency', currency: 'NGN', minimumFractionDigits: 2, maximumFractionDigits: 2,
  }));
  return currencies.get(s.locale)!.format(minor / 100);
}

export function parseAmount(value: string): number | null {
  // Build kobo directly: floating point multiplication can round money incorrectly.
  const normalized = s.locale.startsWith('fr') ? value.trim().replace(',', '.') : value.trim();
  const match = /^(\d+)(?:\.(\d{1,2}))?$/.exec(normalized);
  if (!match) return null;
  const amount = Number(match[1]) * 100 + Number((match[2] ?? '').padEnd(2, '0'));
  return Number.isSafeInteger(amount) ? amount : null;
}

export function amountInput(minor: number): string {
  const amount = (minor / 100).toFixed(2).replace(/\.00$/, '');
  return s.locale.startsWith('fr') ? amount.replace('.', ',') : amount;
}

// Map accepted Nigerian phone formats to one identity so the same number can be detected twice.
export function normalizePhone(value: string): string | null {
  const compact = value.trim().replace(/[ ()-]/g, '');
  const national = compact.startsWith('+234') ? compact.slice(4)
    : compact.startsWith('234') ? compact.slice(3)
      : compact.startsWith('0') ? compact.slice(1) : '';
  return /^[789][01][0-9]{8}$/.test(national) ? `+234${national}` : null;
}

export function localPhone(value: string): string {
  return value.startsWith('+234') ? `0${value.slice(4)}` : value;
}

export function total(recipients: readonly Recipient[]): number {
  return recipients.reduce((sum, recipient) => sum + recipient.amount_minor, 0);
}

export interface RecipientForm {
  phone: string;
  name: string;
  network: Network | '';
  amount: string;
}

export function availableNetworks(config: AppConfig): readonly Network[] {
  if (config.airtime_available === false) return [];
  return NETWORKS.filter((network) => config.available_networks?.includes(network) ?? true);
}

// Compare the draft with wallet limits, supported networks and recipients already in the batch.
export function validateRecipient(
  form: RecipientForm, existing: readonly Recipient[], config: AppConfig,
): Recipient {
  const phone_number = normalizePhone(form.phone);
  if (!phone_number) throw new Error(s.auth.invalidPhone);
  if (existing.some((item) => normalizePhone(item.phone_number) === phone_number)) {
    throw new Error(s.validation.duplicate);
  }
  const name = form.name.trim();
  if (!name || name.length > 80) throw new Error(s.validation.name);
  if (!form.network || !availableNetworks(config).includes(form.network)) throw new Error(s.validation.network);
  const amount_minor = parseAmount(form.amount);
  if (amount_minor === null || amount_minor < config.min_amount_minor
      || amount_minor > config.max_amount_minor) {
    throw new Error(s.validation.amount(money(config.min_amount_minor), money(config.max_amount_minor)));
  }
  if (existing.length >= config.max_recipients) {
    throw new Error(s.validation.limit(config.max_recipients));
  }
  return { phone_number, name, network: form.network, amount_minor };
}

export const statusLabels = new Proxy({} as Record<BatchStatus, string>, {
  get: (_target, key: BatchStatus) => s.status[key],
});

export function dateTime(value: string): string {
  return new Date(value).toLocaleString(s.locale, {
    day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit',
  });
}

export function shortReference(value: string): string {
  return value.slice(0, 8).toUpperCase();
}

export function batchCounts(batch: Batch): string {
  const counts = { successful: 0, failed: 0, pending: 0 };
  for (const item of batch.items) counts[item.status] += 1;
  return (['successful', 'failed', 'pending'] as const)
    .filter((status) => counts[status] > 0)
    .map((status) => `${counts[status]} ${s.status[status].toLocaleLowerCase(s.locale)}`).join(' · ');
}

// Apply history filters to cached batches when the server cannot be reached.
export function filterBatches(
  batches: readonly Batch[], query: string, status: ItemStatus | 'all', network: Network | 'all',
): Batch[] {
  const terms = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  return batches.filter((batch) => batch.items.some((item) => {
    if (status !== 'all' && item.status !== status) return false;
    if (network !== 'all' && item.network !== network) return false;
    const searchable = [item.name, item.phone_number, localPhone(item.phone_number), item.network,
      item.status, amountInput(item.amount_minor), money(item.amount_minor),
      batch.created_at.slice(0, 10), dateTime(batch.created_at)].join(' ').toLowerCase();
    return terms.every((term) => searchable.includes(term) || batch.id.toLowerCase() === term);
  }));
}

export function batchSummary(batch: Batch): string {
  return [
    `${s.receipts.batchTitle}${batch.is_demo ? s.receipts.test : ''}`,
    `${s.receipts.reference}: ${batch.id}`, `${s.receipts.date}: ${dateTime(batch.created_at)}`,
    `${s.receipts.status}: ${statusLabels[batch.status]}`, `${s.receipts.requested}: ${money(batch.total_minor)}`,
    `${s.receipts.successful}: ${money(batch.successful_minor)}`, `${s.receipts.released}: ${money(batch.failed_minor)}`,
    `${s.receipts.reserved}: ${money(batch.pending_minor)}`, '',
    ...batch.items.map((item) => `${item.name} · ${localPhone(item.phone_number)} · ${item.network} · ${money(item.amount_minor)} · ${statusLabels[item.status]}`),
  ].join('\n');
}

export function receiptText(receipt: Receipt): string {
  return [
    `${s.receipts.title}${receipt.is_demo ? s.receipts.test : ''}`,
    `${s.receipts.recipient}: ${receipt.name}`, `${s.receipts.number}: ${localPhone(receipt.phone_number)}`,
    `${s.receipts.network}: ${receipt.network}`, `${s.receipts.amount}: ${money(receipt.amount_minor)}`,
    `${s.receipts.status}: ${statusLabels[receipt.status]}`, `${s.receipts.date}: ${dateTime(receipt.completed_at)}`,
    `${s.receipts.reference}: ${receipt.reference}`, `${s.receipts.batch}: ${receipt.batch_reference}`,
  ].join('\n');
}
