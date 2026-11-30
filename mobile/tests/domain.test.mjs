import assert from 'node:assert/strict';
import { test } from 'node:test';
import {
  batchSummary, filterBatches, normalizePhone, parseAmount, receiptText, validateRecipient,
} from '../src/domain.ts';

const config = { min_amount_minor: 5000, max_amount_minor: 5_000_000, max_recipients: 50 };
const form = { phone: '08012345678', name: 'Ada', network: 'MTN', amount: '100' };

// Compare integer kobo directly to catch rounding errors that would be hard to see on a formatted screen.
test('decimal inputs become exact integer kobo, including floating point trouble cases', () => {
  assert.equal(parseAmount('100.01'), 10001);
  assert.equal(parseAmount('0.29'), 29);
  assert.equal(parseAmount(' 500.5 '), 50050);
  assert.equal(parseAmount('00100'), 10000);
  for (const value of ['', '.', '100.', '1.001', '1e3', '-100', 'NaN', '1,000', '9007199254740991']) {
    assert.equal(parseAmount(value), null, value);
  }
});

test('Nigerian number formats normalize to one identity without accepting foreign numbers', () => {
  for (const number of ['08012345678', '+234 801 234 5678', '2348012345678', '(080) 1234-5678']) {
    assert.equal(normalizePhone(number), '+2348012345678');
  }
  for (const number of ['8012345678', '+12348012345678', '+23408012345678', '081', '0801234abc8']) {
    assert.equal(normalizePhone(number), null);
  }
});

test('a differently formatted duplicate is blocked and limits come from the service', () => {
  const existing = validateRecipient(form, [], config);
  assert.throws(() => validateRecipient({ ...form, phone: '+2348012345678' }, [existing], config), /already/);
  assert.throws(() => validateRecipient({ ...form, amount: '49.99' }, [], config), /amount between/);
  assert.throws(() => validateRecipient({ ...form, amount: '50000.01' }, [], config), /amount between/);
  assert.throws(() => validateRecipient({ ...form, name: '  ' }, [], config), /name/);
  assert.throws(() => validateRecipient({ ...form, network: '' }, [], config), /network/);
  assert.throws(() => validateRecipient(form, [], { ...config, available_networks: ['GLO'] }), /network/);
  assert.throws(() => validateRecipient(form, [], { ...config, airtime_available: false }), /network/);
  assert.equal(validateRecipient({ ...form, amount: '50' }, [], config).amount_minor, 5000);
  assert.equal(validateRecipient({ ...form, amount: '50000' }, [], config).amount_minor, 5_000_000);
});

const batch = {
  id: 'batch-123', total_minor: 30000, created_at: '2026-11-03T10:00:00Z', status: 'processing',
  successful_minor: 10000, failed_minor: 0, pending_minor: 20000, is_demo: true,
  items: [
    { name: 'Ada', phone_number: '+2348012345678', network: 'MTN', amount_minor: 10000, status: 'successful' },
    { name: 'Emeka', phone_number: '+2348022345678', network: 'AIRTEL', amount_minor: 20000, status: 'pending' },
  ],
};

test('history combines recipient, status, and network filters on the same item', () => {
  assert.equal(filterBatches([batch], 'ada', 'pending', 'all').length, 0);
  assert.equal(filterBatches([batch], 'emeka 200', 'pending', 'AIRTEL').length, 1);
  assert.equal(filterBatches([batch], '08012345678 2026-11-03', 'successful', 'MTN').length, 1);
  assert.equal(filterBatches([batch], '', 'all', 'GLO').length, 0);
  const referenceWithName = { ...batch, id: 'ada00000-0000-4000-8000-000000000001' };
  assert.equal(filterBatches([referenceWithName], 'ada', 'pending', 'all').length, 0);
  assert.equal(filterBatches([referenceWithName], referenceWithName.id, 'pending', 'all').length, 1);
});

test('shared summaries keep pending amounts explicit and exclude wallet credentials', () => {
  const summary = batchSummary({ ...batch, token: 'secret-token', wallet: 'private-wallet' });
  assert.match(summary, /Test funds/);
  assert.doesNotMatch(summary, /DEMO/);
  assert.doesNotMatch(batchSummary({ ...batch, is_demo: false }), /Test funds/);
  assert.match(summary, /Still reserved/);
  assert.match(summary, /Pending/);
  assert.match(summary, /batch-123/);
  assert.doesNotMatch(summary, /secret-token|private-wallet/);
  const receipt = receiptText({ ...batch.items[0], reference: 'item-1', batch_reference: batch.id,
    completed_at: batch.created_at, token: 'secret-token', is_demo: true });
  assert.match(receipt, /Successful/);
  assert.doesNotMatch(receipt, /secret-token/);
});
