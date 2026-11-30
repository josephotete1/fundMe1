import assert from 'node:assert/strict';
import test from 'node:test';
import { locales, setLocale, strings } from '../src/strings.ts';
import { amountInput, money, parseAmount, receiptText, validateRecipient } from '../src/domain.ts';

// Compare catalog shapes so a missing French label is caught before its screen renders.
test('locales cover the same interface and error keys', () => {
  function verify(source, target) {
    assert.deepEqual(Object.keys(target).sort(), Object.keys(source).sort());
    for (const [key, value] of Object.entries(source)) {
      assert.equal(typeof target[key], typeof value);
      if (value && typeof value === 'object') verify(value, target[key]);
    }
  }
  verify(locales['en-NG'], locales['fr-NG']);
});

test('French uses exact decimal amounts and localized receipts and errors', () => {
  try {
    setLocale('fr-NG');
    assert.equal(parseAmount('12,30'), 1230);
    assert.equal(parseAmount('1,2,3'), null);
    assert.equal(amountInput(1230), '12,30');
    assert.match(money(1230), /12,30/);
    assert.throws(() => validateRecipient({ phone: 'bad', name: 'Ada', network: 'MTN', amount: '100' }, [], {}), /nigérian/);
    const text = receiptText({ name: 'Ada', phone_number: '+2348031234567', network: 'MTN', amount_minor: 10000,
      status: 'successful', completed_at: '2026-01-01T00:00:00Z', reference: 'ref', batch_reference: 'batch', is_demo: true });
    assert.match(text, /Destinataire: Ada/);
    assert.match(text, /Fonds de test/);
    assert.equal(strings.errors.invalid_pin, 'Le PIN est incorrect.');
  } finally { setLocale('en-NG'); }
});
