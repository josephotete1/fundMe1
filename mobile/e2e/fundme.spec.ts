import { expect, test } from '@playwright/test';
import type { Page, TestInfo } from '@playwright/test';
import AxeBuilder from '@axe-core/playwright';
import type { FundingIntent } from '../src/types';

const api = 'http://127.0.0.1:18081/v1';
const pin = '583196';

async function resolveBatch(page: Page, scenario: 'mixed' | 'successful') {
  await expect(page.getByRole('heading', { name: 'Processing Your Recharge…', exact: true })).toBeVisible();
  const batches = await (await page.request.get(`${api}/batches`)).json();
  const batch = batches.find((item: { is_final: boolean }) => !item.is_final);
  expect(batch).toBeTruthy();
  const response = await page.request.post(`${api}/batches/${batch.id}/simulate`, {
    headers: { Origin: new URL(api).origin }, data: { scenario },
  });
  expect(response.ok()).toBeTruthy();
  await page.getByRole('button', { name: 'Check Status', exact: true }).click();
}

test('hosted export signs in on one origin with its content security policy enabled', async ({ page }) => {
  const apiOrigins = new Set<string>();
  const policyErrors: string[] = [];
  page.on('request', (request) => {
    const url = new URL(request.url());
    if (url.pathname.startsWith('/v1/')) apiOrigins.add(url.origin);
  });
  page.on('console', (message) => {
    if (/content security policy|violates.*directive/i.test(message.text())) policyErrors.push(message.text());
  });
  await register(page, '08010000009');
  expect([...apiOrigins]).toEqual(['http://127.0.0.1:18081']);
  expect(policyErrors).toEqual([]);
  const document = await page.request.get('/');
  expect(document.headers()['content-security-policy']).toContain("connect-src 'self'");
  expect(document.headers()['cache-control']).toBe('no-store');
  expect((await page.request.get('/v1/wallet')).headers()['cache-control']).toBe('no-store');
  await page.reload();
  await unlock(page);
  await expect(page.getByRole('button', { name: 'Recharge Now' })).toBeVisible();
  expect(policyErrors).toEqual([]);
});

test('desktop uses the screen width and keeps a recharge draft when resized', async ({ page }, info) => {
  // This scenario audits multiple screens in both themes and captures full-page images.
  test.setTimeout(240_000);
  await page.setViewportSize({ width: 1440, height: 1000 });
  await register(page, '08010000010', info);
  await expect(page.getByTestId('desktop-sidebar')).toBeVisible();
  const wallet = (await page.getByTestId('desktop-balance-panel').boundingBox())!;
  const recharge = (await page.getByTestId('desktop-recharge-panel').boundingBox())!;
  expect(Math.abs(wallet.y - recharge.y)).toBeLessThan(2);
  expect(recharge.x).toBeGreaterThan(wallet.x + wallet.width);
  expect(wallet.width + recharge.width).toBeGreaterThan(900);
  await accessible(page, 'Desktop home');
  await page.screenshot({ path: info.outputPath('desktop-home.png'), fullPage: true });
  await expect(page.getByRole('button', { name: 'Fund Wallet', exact: true })).toHaveCount(0);
  await page.getByRole('button', { name: 'View wallet', exact: true }).click();
  await expect(page.getByTestId('funding-columns')).toBeVisible();
  await accessible(page, 'Desktop wallet');
  await page.getByRole('button', { name: 'New recharge', exact: true }).click();
  await addRecipient(page, 'Ada', '08012345678', '500');
  await addRecipient(page, 'Emeka', '08022345678', '500', 'AIRTEL');
  await page.getByLabel('Enter Amount per Number', { exact: true }).fill('200');
  await accessible(page, 'Desktop recharge');
  await page.screenshot({ path: info.outputPath('desktop-recharge.png'), fullPage: true });
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(page.getByTestId('desktop-sidebar')).toHaveCount(0);
  await expect(page.getByLabel('Enter Amount per Number', { exact: true })).toHaveValue('200');
  await expect(page.getByRole('button', { name: 'Edit Ada', exact: true })).toBeVisible();
  await page.setViewportSize({ width: 1024, height: 768 });
  await expect(page.getByTestId('desktop-sidebar')).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(1024);
  await page.getByRole('button', { name: 'Review Batch', exact: true }).click();
  await expect(page.getByTestId('review-columns')).toBeVisible();
  await page.getByLabel('Enter your 6-digit PIN', { exact: true }).fill(pin);
  await page.setViewportSize({ width: 1440, height: 1000 });
  await accessible(page, 'Desktop review');
  await page.screenshot({ path: info.outputPath('desktop-review.png'), fullPage: true });
  await page.getByRole('tab', { name: 'Profile', exact: true }).click();
  await expect(page.getByTestId('settings-columns')).toBeVisible();
  await accessible(page, 'Desktop profile');
  await page.getByRole('button', { name: 'Dark', exact: true }).click();
  await page.getByRole('tab', { name: 'Home', exact: true }).click();
  await accessible(page, 'Desktop dark home');
  await page.screenshot({ path: info.outputPath('desktop-dark.png'), fullPage: true });
  await page.getByRole('button', { name: 'Lock fundMe', exact: true }).click();
  await expect(page.getByTestId('desktop-sidebar')).not.toBeVisible();
  await expect(page.getByTestId('wallet-balance')).not.toBeVisible();
  await unlock(page);
  await expect(page.getByTestId('desktop-sidebar')).toBeVisible();
});

test('funding survives a lost response, preserves older pages, and opens only hosted checkout', async ({ page }, info) => {
  test.setTimeout(150_000);
  const keys: string[] = [];
  const bodies: unknown[] = [];
  let current: FundingIntent | null = null;
  const older: FundingIntent[] = Array.from({ length: 25 }, (_, index) => ({
    id: `deposit-${index + 1}`, reference: `fm_history_${index + 1}`,
    amount_minor: 10_000, currency: 'NGN', status: 'credited', checkout_url: null,
    created_at: new Date(Date.UTC(2026, 9, 31 - index)).toISOString(), credited_at: null,
  }));
  // Provider-facing UI responses are controlled here; backend contract tests
  // exercise the real funding endpoints and accounting independently.
  await page.route('**/v1/config', async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...await response.json(), funding_available: true } });
  });
  await page.route('**/v1/funding**', async (route) => {
    const request = route.request();
    const url = new URL(request.url());
    if (request.method() === 'POST' && url.pathname === '/v1/funding') {
      keys.push(request.headers()['idempotency-key']!); bodies.push(request.postDataJSON());
      if (keys.length === 1) return route.abort('failed');
      current = { id: `current-deposit-${keys.length}`, reference: `fm_saved_checkout_${keys.length}`, amount_minor: 25_000,
        currency: 'NGN', status: 'pending', checkout_url: 'https://checkout.flutterwave.com/v3/hosted/pay/fixture',
        created_at: new Date().toISOString(), credited_at: null };
      return route.fulfill({ status: 201, json: current });
    }
    if (url.pathname.endsWith('/lookup')) return current
      ? route.fulfill({ json: current })
      : route.fulfill({ status: 404, json: { error: { code: 'funding_not_found', message: 'Payment not found.' } } });
    if (url.pathname.endsWith('/refresh')) {
      current = { ...current!, status: 'credited', credited_at: new Date().toISOString() };
      return route.fulfill({ json: current });
    }
    const entries = current ? [current, ...older] : older;
    return route.fulfill({ json: url.searchParams.has('cursor')
      ? { items: entries.slice(20), next_cursor: null }
      : { items: entries.slice(0, 20), next_cursor: 'older-page' } });
  });
  await page.context().route('https://checkout.flutterwave.com/**', (route) => route.fulfill({
    contentType: 'text/html', body: '<title>Checkout contract</title>',
  }));
  await register(page, '08010000007');
  await page.getByRole('button', { name: 'Fund Wallet', exact: true }).click();
  await page.getByLabel('Amount to add (₦)', { exact: true }).fill('250');
  await expect(page.getByLabel('Email for your payment receipt', { exact: true })).toHaveValue('adeola.08010000007@example.com');
  await page.getByLabel('Email for your payment receipt', { exact: true }).fill('adeola@example.com');
  await page.getByRole('button', { name: 'Continue to Secure Checkout', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Continue This Payment', exact: true })).toBeVisible();
  expect(keys).toHaveLength(1);
  await page.reload();
  await unlock(page);
  await page.getByRole('tab', { name: 'Wallet', exact: true }).click();
  await expect(page.getByLabel('Amount to add (₦)', { exact: true })).toHaveValue('250');
  expect(keys).toHaveLength(1);
  await page.getByRole('button', { name: 'Continue This Payment', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Open Flutterwave Checkout', exact: true })).toBeVisible();
  expect(keys).toHaveLength(2); expect(keys[0]).toBe(keys[1]); expect(bodies[0]).toEqual(bodies[1]);
  await accessible(page, 'Wallet funding');
  await page.screenshot({ path: info.outputPath('10-wallet-funding.png'), fullPage: true });
  const [checkout] = await Promise.all([
    page.context().waitForEvent('page'),
    page.getByRole('button', { name: 'Open Flutterwave Checkout', exact: true }).click(),
  ]);
  await checkout.waitForURL('https://checkout.flutterwave.com/v3/hosted/pay/fixture');
  await checkout.close();
  await page.getByRole('button', { name: 'Load More', exact: true }).click();
  await expect(page.getByText('fm_history_25', { exact: true })).toBeVisible();
  await page.waitForResponse((response) => response.url().includes('/funding/lookup?'));
  await expect(page.getByText('fm_history_25', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Check Payment', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Add More Money', exact: true })).toBeVisible();
  expect(keys).toHaveLength(2);
  await page.getByRole('button', { name: 'Add More Money', exact: true }).click();
  await page.getByLabel('Amount to add (₦)', { exact: true }).fill('250');
  await page.getByRole('button', { name: 'Continue to Secure Checkout', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Start Another Payment', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Start Another Payment', exact: true }).click();
  await expect(page.getByLabel('Amount to add (₦)', { exact: true })).toBeEditable();
  await expect(page.getByText('fm_saved_checkout_3', { exact: true })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Open Payment', exact: true })).toBeVisible();
  expect(keys).toHaveLength(3); expect(keys[2]).not.toBe(keys[1]);
});

test('a shortfall keeps the draft and a rejected receipt email can be corrected', async ({ page }) => {
  await register(page, '08010000012');
  const config = await (await page.request.get(`${api}/config`)).json();
  await page.route('**/v1/config', (route) => route.fulfill({
    json: { ...config, available_networks: ['MTN'], funding_available: true },
  }));
  await page.reload();
  await unlock(page);
  await page.getByRole('button', { name: 'Recharge Now', exact: true }).click();
  await page.getByRole('button', { name: 'Add a Number', exact: true }).click();
  await expect(page.getByRole('button', { name: 'GLO', exact: true })).toHaveCount(0);
  await fillRecipient(page, 'Ada', '08012345678', '11000');
  await page.getByRole('button', { name: 'Add to Batch', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Review Batch', exact: true })).toBeDisabled();
  await page.getByRole('button', { name: 'Fund Wallet', exact: true }).click();
  const email = page.getByLabel('Email for your payment receipt', { exact: true });
  const amount = page.getByLabel('Amount to add (₦)', { exact: true });
  await amount.fill('1000');
  await email.fill('adeola..test@example.com');
  const rejected = page.waitForResponse((response) => response.url().endsWith('/v1/funding') && response.request().method() === 'POST');
  await page.getByRole('button', { name: 'Continue to Secure Checkout', exact: true }).click();
  expect((await rejected).status()).toBe(422);
  await expect(page.getByText('Enter a valid email address for your receipt.')).toBeVisible();
  await expect(amount).toHaveValue('1000');
  await email.fill('adeola@example.com');
  const corrected = page.waitForResponse((response) => response.url().endsWith('/v1/funding') && response.request().method() === 'POST');
  await page.getByRole('button', { name: 'Continue to Secure Checkout', exact: true }).click();
  const unavailable = await corrected;
  expect((await unavailable.json()).error.code).toBe('funding_unavailable');
  expect(unavailable.request().headers()['idempotency-key']).not.toBe((await rejected).request().headers()['idempotency-key']);
  await expect(email).toBeEditable();
  await page.getByRole('button', { name: 'Back to my recharge', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Edit Ada', exact: true })).toBeVisible();
  await page.goto('/?payment_return=1');
  await unlock(page);
  await expect(page.getByRole('heading', { name: 'My Wallet', exact: true })).toBeVisible();
  await expect(amount).toBeEditable();
  await expect(amount).toHaveValue('');
});

test('French preferences persist and decimal thresholds reach the server exactly', async ({ page }) => {
  await register(page, '08010000008');
  await page.getByRole('tab', { name: 'Profile', exact: true }).click();
  await page.getByRole('button', { name: 'Français', exact: true }).click();
  await expect(page.getByText('Langue', { exact: true })).toBeVisible();
  const threshold = page.getByLabel('Seuil de solde faible (₦)', { exact: true });
  await threshold.fill('1234,56');
  await page.getByRole('button', { name: 'Enregistrer les préférences', exact: true }).click();
  await expect(page.getByText('Vos préférences sont enregistrées.', { exact: true })).toBeVisible();
  expect((await (await page.request.get(`${api}/preferences`)).json()).low_balance_threshold_minor).toBe(123_456);
  await page.reload();
  await page.getByLabel('Votre PIN à 6 chiffres', { exact: true }).fill(pin);
  await page.getByRole('button', { name: 'Déverrouiller fundMe', exact: true }).click();
  await page.getByRole('tab', { name: 'Profil', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Français', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(threshold).toHaveValue('1234,56');
});

// Run accessibility checks on the page the test has actually reached, including its active theme.
async function accessible(page: Page, name: string) {
  const result = await new AxeBuilder({ page }).withTags(['wcag2a', 'wcag2aa', 'wcag21a', 'wcag21aa']).analyze();
  expect.soft(result.violations, `${name}: ${JSON.stringify(result.violations.map((item) => ({ id: item.id, nodes: item.nodes.map((node) => node.html) })))}`).toEqual([]);
}

// Use the visible registration form so later payment scenarios begin with a real session in the isolated API.
async function register(page: Page, number: string, info?: TestInfo) {
  await page.goto('/');
  await expect(page.getByRole('button', { name: 'Get Started', exact: true })).toBeVisible();
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual((page.viewportSize()!).width);
  if (info) { await accessible(page, 'Welcome'); await page.screenshot({ path: info.outputPath('01-welcome.png'), fullPage: true }); }
  await page.getByRole('button', { name: 'Sign In', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Welcome Back', exact: true })).toBeVisible();
  if (info) { await accessible(page, 'Sign in'); await page.screenshot({ path: info.outputPath('02-sign-in.png'), fullPage: true }); }
  await page.getByRole('button', { name: 'Create an account', exact: true }).click();
  await page.getByLabel('Your name', { exact: true }).fill('Adeola');
  await page.getByLabel('Email address', { exact: true }).fill(`adeola.${number}@example.com`);
  await page.getByLabel('Phone number', { exact: true }).fill(number);
  const [requested] = await Promise.all([
    page.waitForResponse((response) => response.url().endsWith('/v1/auth/request-code')),
    page.getByRole('button', { name: 'Send Verification Code' }).click(),
  ]);
  const challenge = await requested.json();
  expect(challenge.channel).toBe('email');
  await expect(page.getByRole('heading', { name: challenge.delivery === 'email' ? 'Check Your Email' : 'Enter Your Verification Code', exact: true })).toBeVisible();
  if (challenge.delivery === 'terminal') {
    await expect(page.getByText('Verification codes for this local session appear in the backend terminal. No email or SMS is sent.', { exact: true })).toBeVisible();
    await expect(page.getByText(/Enter the code sent to/)).toHaveCount(0);
  }
  await page.getByLabel('Verification code', { exact: true }).fill('246810');
  await page.getByLabel('Create a 6-digit PIN', { exact: true }).fill(pin);
  await page.getByLabel('Confirm your PIN', { exact: true }).fill(pin);
  const verified = page.waitForResponse((response) => response.url().endsWith('/v1/auth/verify-code') && response.request().method() === 'POST');
  await page.getByRole('button', { name: 'Create Account', exact: true }).click();
  expect((await verified).ok()).toBe(true);
  await expect(page.getByRole('heading', { name: 'Keep This Code Safe' })).toBeVisible();
  const recovery = (await page.getByTestId('recovery-code').innerText()).replaceAll(' ', '');
  await page.getByRole('checkbox', { name: 'I have saved my recovery code' }).click();
  await page.getByRole('button', { name: 'Open My Wallet' }).click();
  await expect(page.getByRole('button', { name: 'Recharge Now' })).toBeVisible();
  const stored = await page.evaluate(() => Object.values(localStorage).join('\n'));
  expect(stored).not.toContain('Adeola');
  expect(stored).not.toContain(number);
  expect(stored).not.toContain(`adeola.${number}@example.com`);
  return recovery;
}

async function unlock(page: Page) {
  await page.getByLabel('Your 6-digit PIN', { exact: true }).fill(pin);
  await page.getByRole('button', { name: 'Unlock fundMe', exact: true }).click();
}

async function fillRecipient(page: Page, name: string, phone: string, amount: string, network = 'MTN') {
  await page.getByLabel('Phone number', { exact: true }).fill(phone);
  await page.getByLabel('Recipient name', { exact: true }).fill(name);
  await page.getByRole('button', { name: network, exact: true }).click();
  await page.getByLabel('Amount (₦)', { exact: true }).fill(amount);
}

async function addRecipient(page: Page, name: string, phone: string, amount: string, network = 'MTN') {
  await page.getByRole('button', { name: 'Add a Number', exact: true }).click();
  await fillRecipient(page, name, phone, amount, network);
  await page.getByRole('button', { name: 'Add to Batch', exact: true }).click();
}

async function confirmBatch(page: Page) {
  await page.getByRole('button', { name: 'Review Batch', exact: true }).click();
  await page.getByLabel('Enter your 6-digit PIN', { exact: true }).fill(pin);
  await page.getByRole('button', { name: 'Confirm Batch', exact: true }).click();
}

test('reference screens, secure confirmation, mixed outcomes, receipts and history', async ({ page }, info) => {
  // This flow includes full WCAG analysis on eight screens as well as financial assertions.
  test.setTimeout(240_000);
  const errors: string[] = [];
  page.on('pageerror', (error) => errors.push(error.message));
  await register(page, '08010000001', info);
  await expect(page.getByTestId('wallet-balance')).toHaveText('••••••');
  await page.getByRole('button', { name: 'Show balance' }).click();
  await expect(page.getByTestId('wallet-balance')).toContainText('10,000.00');
  await accessible(page, 'Home');
  await page.screenshot({ path: info.outputPath('03-home.png'), fullPage: true });
  await page.evaluate(() => window.dispatchEvent(new Event('blur')));
  await expect(page.getByTestId('wallet-balance')).toHaveText('••••••');
  await page.getByRole('button', { name: 'Recharge Now' }).click();
  await page.getByRole('button', { name: 'Add from Contacts' }).click();
  await expect(page.getByText(/Phone contacts are available in the Android app/)).toBeVisible();
  await addRecipient(page, 'Ada', '08012345678', '500');
  await page.getByRole('button', { name: 'Add a Number', exact: true }).click();
  await fillRecipient(page, 'Ada again', '+2348012345678', '500');
  await page.getByRole('button', { name: 'Add to Batch', exact: true }).click();
  await expect(page.getByRole('alert')).toContainText('already in your batch');
  await page.getByRole('button', { name: 'Close', exact: true }).click();
  await page.getByRole('button', { name: 'Add a Number', exact: true }).click();
  await fillRecipient(page, 'Emeka', '08022345678', '50000', 'AIRTEL');
  await expect(page.getByRole('alert')).toContainText('The whole batch is blocked');
  await page.getByLabel('Amount (₦)', { exact: true }).fill('500');
  await page.getByRole('button', { name: 'Add to Batch', exact: true }).click();
  await addRecipient(page, 'Zainab', '08032345678', '500', 'GLO');
  await accessible(page, 'Recharge');
  await page.screenshot({ path: info.outputPath('04-recharge.png'), fullPage: true });
  await page.getByRole('button', { name: 'Review Batch', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Confirm Batch', exact: true })).toBeDisabled();
  await page.getByLabel('Enter your 6-digit PIN', { exact: true }).fill('999999');
  await page.getByRole('button', { name: 'Confirm Batch', exact: true }).click();
  await expect(page.getByRole('alert')).toContainText('PIN is incorrect');
  expect((await (await page.request.get(`${api}/wallet`)).json()).reserved_minor).toBe(0);
  await page.getByRole('button', { name: 'Dismiss message' }).click();
  await page.getByLabel('Enter your 6-digit PIN', { exact: true }).fill(pin);
  await accessible(page, 'Review');
  await page.screenshot({ path: info.outputPath('05-review.png'), fullPage: true });
  await page.getByRole('button', { name: 'Confirm Batch', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Processing Your Recharge…', exact: true })).toBeVisible();
  await accessible(page, 'Processing');
  await page.screenshot({ path: info.outputPath('06-processing.png'), fullPage: true });
  let wallet = await (await page.request.get(`${api}/wallet`)).json();
  expect(wallet.reserved_minor).toBe(150_000);
  await expect(page.getByRole('button', { name: 'Test Controls', exact: true })).toHaveCount(0);
  await resolveBatch(page, 'mixed');
  await expect(page.getByRole('button', { name: 'Receipt for Ada' })).toBeVisible();
  wallet = await (await page.request.get(`${api}/wallet`)).json();
  expect(wallet.reserved_minor).toBe(50_000);
  expect(wallet.available_minor).toBe(900_000);
  await page.getByRole('button', { name: 'Receipt for Ada' }).click();
  await expect(page.getByRole('heading', { name: 'Recharge receipt', exact: true })).toBeVisible();
  await expect(page.getByText(/Recipient: Ada/)).toContainText('Test funds');
  await page.getByRole('button', { name: 'Close preview' }).click();
  await resolveBatch(page, 'successful');
  await expect(page.getByRole('heading', { name: 'Batch Completed', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Share Batch Summary', exact: true }).click();
  await expect(page.getByText(/fundMe — Batch summary/)).toContainText('Still reserved:');
  await page.context().grantPermissions(['clipboard-read', 'clipboard-write']);
  await page.getByRole('button', { name: 'Copy to share', exact: true }).click();
  expect(await page.evaluate(() => navigator.clipboard.readText())).toContain('Test funds');
  await page.getByRole('button', { name: 'Back to Home', exact: true }).click();
  await page.getByRole('tab', { name: 'History', exact: true }).click();
  await expect(page.getByRole('button', { name: /^Airtime Recharge/ })).toHaveCount(1);
  await accessible(page, 'History');
  await page.screenshot({ path: info.outputPath('08-history.png'), fullPage: true });
  await page.getByRole('button', { name: 'Search history', exact: true }).click();
  await page.getByRole('textbox', { name: 'Search history', exact: true }).fill('ada');
  await page.getByRole('button', { name: 'Filter history', exact: true }).click();
  await page.getByRole('button', { name: 'Failed', exact: true }).click();
  await expect(page.getByText('No transactions to show', { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Successful', exact: true }).click();
  await expect(page.getByRole('button', { name: /^Airtime Recharge/ })).toHaveCount(1);
  await page.getByRole('tab', { name: 'Home', exact: true }).click();
  await page.getByRole('button', { name: 'Recharge Now' }).click();
  await page.getByRole('button', { name: 'Use recent recipient Ada' }).click();
  await expect(page.getByLabel('Amount (₦)', { exact: true })).toHaveValue('');
  await page.getByLabel('Amount (₦)', { exact: true }).fill('500');
  await page.getByRole('button', { name: 'Add to Batch', exact: true }).click();
  await confirmBatch(page);
  await resolveBatch(page, 'successful');
  await expect(page.getByRole('heading', { name: 'Recharge Successful!', exact: true })).toBeVisible();
  await accessible(page, 'Successful recharge');
  await page.screenshot({ path: info.outputPath('07-success.png'), fullPage: true });
  await page.getByRole('button', { name: 'View Receipt', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Batch receipts', exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Close preview' }).click();
  await page.getByRole('button', { name: 'Back to Home', exact: true }).click();
  await page.getByRole('tab', { name: 'Profile', exact: true }).click();
  await page.getByLabel('Low-balance threshold (₦)', { exact: true }).fill('9000');
  await page.getByRole('button', { name: 'Save Preferences', exact: true }).click();
  await expect(page.getByText('Your preferences have been saved.', { exact: true })).toBeVisible();
  expect((await (await page.request.get(`${api}/preferences`)).json()).low_balance_threshold_minor).toBe(900_000);
  await page.getByRole('button', { name: 'Dark', exact: true }).click();
  await page.reload();
  await unlock(page);
  await expect(page.getByTestId('wallet-balance')).toHaveText('••••••');
  await page.getByRole('tab', { name: 'Profile', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Dark', exact: true })).toHaveAttribute('aria-pressed', 'true');
  await expect(page.getByLabel('Low-balance threshold (₦)', { exact: true })).toHaveValue('9000');
  await accessible(page, 'Dark profile');
  await page.screenshot({ path: info.outputPath('09-profile-dark.png'), fullPage: true });
  await page.getByRole('tab', { name: 'Home', exact: true }).click();
  await page.getByRole('button', { name: 'Notifications', exact: true }).click();
  await expect(page.getByText('Your batch is complete', { exact: true })).toHaveCount(2);
  await page.getByRole('button', { name: 'Mark All as Read', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Mark All as Read', exact: true })).toHaveCount(0);
  expect(errors).toEqual([]);
});

test('a lost response survives reopening without a second purchase request', async ({ page }) => {
  await register(page, '08010000002');
  let posts = 0;
  let batchId = '';
  page.on('request', (req) => { if (req.method() === 'POST' && req.url().endsWith('/batches')) posts += 1; });
  await page.route('**/v1/batches/lookup?**', (route) => route.abort('failed'));
  await page.route('**/v1/batches', async (route) => {
    if (route.request().method() !== 'POST') return route.continue();
    const response = await route.fetch();
    batchId = (await response.json()).id;
    await route.abort('failed');
  });
  await page.getByRole('button', { name: 'Recharge Now' }).click();
  await addRecipient(page, 'Chidi', '08042345678', '100');
  await confirmBatch(page);
  await expect(page.getByRole('button', { name: 'Check previous submission' })).toBeVisible();
  await expect(page.getByText(/Offline — balance may be outdated/)).toBeVisible();
  await expect(page.getByRole('button', { name: 'Refresh wallet', exact: true })).toBeEnabled();
  await page.unroute('**/v1/batches/lookup?**');
  await page.unroute('**/v1/batches');
  await page.reload();
  await unlock(page);
  await expect(page.getByRole('heading', { name: 'Processing Your Recharge…', exact: true })).toBeVisible();
  await expect(page.getByText(new RegExp(`Reference: ${batchId}`))).toBeVisible();
  expect(posts).toBe(1);
  expect((await (await page.request.get(`${api}/batches`)).json()).length).toBe(1);
});

test('an unreceived submission retries only with the original identity and a fresh PIN', async ({ page }) => {
  await register(page, '08010000003');
  const keys: string[] = [];
  await page.route('**/v1/batches', async (route) => {
    if (route.request().method() !== 'POST') return route.continue();
    keys.push(route.request().headers()['idempotency-key']!);
    if (keys.length === 1) return route.abort('failed');
    return route.continue();
  });
  await page.getByRole('button', { name: 'Recharge Now' }).click();
  await addRecipient(page, 'Bisi', '08052345678', '100');
  await confirmBatch(page);
  await page.getByRole('button', { name: 'Check previous submission' }).click();
  await expect(page.getByRole('heading', { name: 'Check Your Submission' })).toBeVisible();
  await expect(page.getByRole('button', { name: 'Retry This Same Batch' })).toBeDisabled();
  await page.getByLabel('Enter your 6-digit PIN', { exact: true }).fill(pin);
  await page.getByRole('button', { name: 'Retry This Same Batch', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Processing Your Recharge…', exact: true })).toBeVisible();
  expect(keys).toHaveLength(2);
  expect(keys[0]).toBe(keys[1]);
  expect((await (await page.request.get(`${api}/batches`)).json()).length).toBe(1);
});

test('offline viewing blocks spending, narrow screens fit, and connectivity recovers', async ({ page }, info) => {
  await register(page, '08010000004');
  await page.getByRole('button', { name: 'Recharge Now' }).click();
  await addRecipient(page, 'Tunde', '08062345678', '100');
  await confirmBatch(page);
  await page.getByRole('button', { name: 'View History', exact: true }).click();
  await page.route('**/v1/**', (route) => route.abort('internetdisconnected'));
  await page.getByRole('button', { name: 'Refresh wallet', exact: true }).click();
  await expect(page.getByText(/Offline — balance may be outdated/)).toBeVisible();
  await expect(page.getByRole('button', { name: /^Airtime Recharge/ })).toHaveCount(1);
  await page.setViewportSize({ width: 320, height: 740 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(320);
  await page.screenshot({ path: info.outputPath('10-offline-history-narrow.png'), fullPage: true });
  await page.getByRole('tab', { name: 'Home', exact: true }).click();
  await expect(page.getByTestId('wallet-balance')).toHaveText('••••••');
  await page.getByRole('button', { name: 'Recharge Now' }).click();
  await addRecipient(page, 'Tunde', '08062345678', '100');
  await expect(page.getByRole('button', { name: 'Review Batch', exact: true })).toBeDisabled();
  await page.unroute('**/v1/**');
  await page.evaluate(() => window.dispatchEvent(new Event('online')));
  await expect(page.getByText(/Offline — balance may be outdated/)).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Review Batch', exact: true })).toBeEnabled();
});

test('locking hides private sheets and preserves recipient drafts', async ({ page }) => {
  await register(page, '08010000005');
  await page.getByRole('button', { name: 'Recharge Now' }).click();
  await addRecipient(page, 'Bola', '08072345678', '500');
  await page.getByRole('button', { name: 'Add a Number', exact: true }).click();
  await page.getByLabel('Recipient name', { exact: true }).fill('Sade');
  await page.evaluate(() => {
    Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => 'hidden' });
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await expect(page.getByRole('button', { name: 'Unlock fundMe' })).toBeVisible();
  await expect(page.getByLabel('Recipient name', { exact: true })).not.toBeVisible();
  const privateAction = page.getByRole('button', { name: 'Add from Contacts', exact: true, includeHidden: true });
  await expect(privateAction).toHaveCount(1);
  await expect(privateAction).not.toBeVisible();
  await page.evaluate(() => {
    Object.defineProperty(document, 'visibilityState', { configurable: true, get: () => 'visible' });
    document.dispatchEvent(new Event('visibilitychange'));
  });
  await unlock(page);
  await expect(page.getByLabel('Recipient name', { exact: true })).toHaveValue('Sade');
  await page.getByRole('button', { name: 'Close', exact: true }).click();
  await expect(page.getByText('Bola', { exact: true })).toBeVisible();
  expect((await (await page.request.get(`${api}/batches`)).json()).length).toBe(0);
});

test('replacing a recovery code verifies email and PIN and preserves the wallet', async ({ page }) => {
  const original = await register(page, '08010000006');
  const balance = (await (await page.request.get(`${api}/wallet`)).json()).available_minor;
  await page.getByRole('tab', { name: 'Profile', exact: true }).click();
  await page.getByRole('button', { name: 'Replace Recovery Code', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Replace Your Recovery Code', exact: true })).toBeVisible();
  await expect(page.getByLabel('Email address', { exact: true })).toHaveValue('adeola.08010000006@example.com');
  await page.getByRole('button', { name: 'Send Verification Code', exact: true }).click();
  await page.getByLabel('Verification code', { exact: true }).fill('246810');
  await page.getByLabel('Your 6-digit PIN', { exact: true }).fill('000000');
  await page.getByRole('button', { name: 'Replace Recovery Code', exact: true }).click();
  await expect(page.getByRole('alert')).toContainText('PIN is incorrect');
  await page.getByLabel('Your 6-digit PIN', { exact: true }).fill(pin);
  await page.getByRole('button', { name: 'Replace Recovery Code', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Keep This Code Safe' })).toBeVisible();
  expect((await page.getByTestId('recovery-code').innerText()).replaceAll(' ', '')).not.toBe(original);
  await page.getByRole('checkbox', { name: 'I have saved my recovery code' }).click();
  await page.getByRole('button', { name: 'Open My Wallet' }).click();
  await expect(page.getByRole('button', { name: 'Recharge Now' })).toBeVisible();
  expect((await (await page.request.get(`${api}/wallet`)).json()).available_minor).toBe(balance);
  await page.reload();
  await unlock(page);
  await expect(page.getByRole('button', { name: 'Recharge Now' })).toBeVisible();
});

test('email sign-in and PIN recovery keep the same account and wallet', async ({ page }, info) => {
  test.setTimeout(150_000);
  const email = 'adeola.08010000011@example.com';
  let delivery: 'terminal' | 'email' = 'terminal';
  const requests: { email: string; phone_number: string; purpose: string; locale: string }[] = [];
  // Match the email-only production configuration while using isolated test codes.
  await page.route('**/v1/auth/options', (route) => route.fulfill({ json: { channels: ['email'], default_channel: 'email' } }));
  await page.route('**/v1/auth/request-code', async (route) => {
    const response = await route.fetch();
    await route.fulfill({ response, json: { ...await response.json(), delivery } });
  });
  page.on('request', (request) => {
    if (request.url().endsWith('/v1/auth/request-code')) requests.push(request.postDataJSON());
  });
  const recovery = await register(page, '08010000011');
  delivery = 'email';
  const original = await (await page.request.get(`${api}/auth/me`)).json();
  const balance = (await (await page.request.get(`${api}/wallet`)).json()).available_minor;
  await page.getByRole('tab', { name: 'Profile', exact: true }).click();
  await expect(page.getByText(email, { exact: true })).toBeVisible();
  await page.getByRole('button', { name: 'Sign Out', exact: true }).click();
  await page.getByRole('button', { name: 'Sign In', exact: true }).click();
  await expect(page.getByLabel('Phone number', { exact: true })).toHaveCount(0);
  await expect(page.getByRole('button', { name: 'Use phone number instead', exact: true })).toHaveCount(0);
  await page.getByLabel('Email address', { exact: true }).fill(email);
  await page.getByRole('button', { name: 'Send Verification Code', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Check Your Email', exact: true })).toBeVisible();
  await accessible(page, 'Email verification');
  await page.screenshot({ path: info.outputPath('email-verification.png'), fullPage: true });
  await page.getByLabel('Verification code', { exact: true }).fill('000000');
  await page.getByLabel('Your 6-digit PIN', { exact: true }).fill(pin);
  await page.getByRole('button', { name: 'Sign In', exact: true }).click();
  await expect(page.getByRole('alert')).toContainText('verification code is incorrect');
  await page.getByLabel('Verification code', { exact: true }).fill('246810');
  await page.getByRole('button', { name: 'Sign In', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Recharge Now', exact: true })).toBeVisible();
  expect((await (await page.request.get(`${api}/auth/me`)).json()).id).toBe(original.id);
  await page.reload();
  await page.getByRole('button', { name: 'Forgot your PIN?', exact: true }).click();
  await expect(page.getByLabel('Email address', { exact: true })).toHaveValue(email);
  await page.getByRole('button', { name: 'Send Verification Code', exact: true }).click();
  await page.getByLabel('Verification code', { exact: true }).fill('246810');
  await page.getByLabel('Create a 6-digit PIN', { exact: true }).fill('628397');
  await page.getByLabel('Confirm your PIN', { exact: true }).fill('628397');
  await page.getByRole('button', { name: 'Recover Account', exact: true }).click();
  await expect(page.getByRole('alert')).toContainText('recovery code is incorrect');
  await page.getByLabel('Recovery code', { exact: true }).fill(recovery);
  await page.getByRole('button', { name: 'Recover Account', exact: true }).click();
  await expect(page.getByRole('heading', { name: 'Keep This Code Safe', exact: true })).toBeVisible();
  expect((await page.getByTestId('recovery-code').innerText()).replaceAll(' ', '')).not.toBe(recovery);
  await page.getByRole('checkbox', { name: 'I have saved my recovery code' }).click();
  await page.getByRole('button', { name: 'Open My Wallet', exact: true }).click();
  await expect(page.getByRole('button', { name: 'Recharge Now', exact: true })).toBeVisible();
  expect((await (await page.request.get(`${api}/auth/me`)).json()).id).toBe(original.id);
  expect((await (await page.request.get(`${api}/wallet`)).json()).available_minor).toBe(balance);
  expect(requests.map(({ email: address, phone_number, purpose, locale }) => ({ email: address, phone_number, purpose, locale }))).toEqual([
    { email, phone_number: '08010000011', purpose: 'register', locale: 'en-NG' },
    { email, phone_number: '', purpose: 'signin', locale: 'en-NG' },
    { email, phone_number: '', purpose: 'recover', locale: 'en-NG' },
  ]);
});
