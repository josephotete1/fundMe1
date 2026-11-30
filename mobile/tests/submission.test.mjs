import assert from 'node:assert/strict';
import { test } from 'node:test';
import { ApiError } from '../src/api.ts';
import { SubmissionController } from '../src/submission.ts';

const recipients = [{ phone_number: '+2348012345678', name: 'Ada', network: 'MTN', amount_minor: 10000 }];
const batch = { id: 'saved-batch', items: recipients, status: 'pending' };

// Record storage and HTTP calls in one list so tests can assert which happened first.
function fixture() {
  let durable = null;
  let sequence = 0;
  const calls = [];
  const store = {
    async load() { return durable ? structuredClone(durable) : null; },
    async save(value) { calls.push(['save', value.key]); durable = structuredClone(value); },
    async clear() { calls.push(['clear']); durable = null; },
  };
  const api = {
    async createBatch(key, items) { calls.push(['post', key, structuredClone(items)]); return batch; },
    async lookupBatch(key) { calls.push(['get', key]); return batch; },
  };
  const controller = () => new SubmissionController(api, store, () => `submission-key-${++sequence}`);
  return { api, store, calls, controller };
}

test('saves identity before submitting and clears it only after the response', async () => {
  const f = fixture();
  const controller = f.controller();
  await controller.initialize();
  assert.equal(await controller.submit(recipients), batch);
  assert.deepEqual(f.calls.map(([operation]) => operation), ['save', 'post', 'clear']);
  assert.equal(controller.pending, null);
});

test('a storage failure prevents dispatch entirely', async () => {
  const f = fixture();
  f.store.save = async () => { throw new Error('disk full'); };
  const controller = f.controller();
  await controller.initialize();
  await assert.rejects(controller.submit(recipients), /Nothing was submitted/);
  assert.equal(f.calls.length, 0);
});

test('restart after a lost response recovers with GET and never replays POST', async () => {
  const f = fixture();
  f.api.createBatch = async (key) => {
    f.calls.push(['post', key]);
    throw new ApiError('Timed out', 0, 'connection_error');
  };
  const before = f.controller();
  await before.initialize();
  await assert.rejects(before.submit(recipients), /Timed out/);
  const after = f.controller();
  await after.initialize();
  assert.equal(await after.recover(), batch);
  assert.deepEqual(f.calls.map(([operation]) => operation), ['save', 'post', 'get', 'clear']);
  assert.equal(after.pending, null);
});

test('a 404 during recovery keeps the identity and an explicit retry reuses its exact payload', async () => {
  const f = fixture();
  const post = f.api.createBatch;
  f.api.createBatch = async () => { throw new ApiError('Timed out', 0, 'connection_error'); };
  f.api.lookupBatch = async () => { throw new ApiError('Not found', 404, 'batch_not_found'); };
  const controller = f.controller();
  await controller.initialize();
  const draft = structuredClone(recipients);
  await assert.rejects(controller.submit(draft));
  const key = controller.pending.key;
  draft[0].amount_minor = 99999;
  assert.equal(await controller.recover(), null);
  await assert.rejects(controller.submit(recipients), /previous submission/);
  f.api.createBatch = post;
  await controller.retry();
  assert.deepEqual(f.calls.find(([operation]) => operation === 'post'), ['post', key, recipients]);
});

test('two simultaneous taps cannot create two requests', async () => {
  const f = fixture();
  let finish;
  f.api.createBatch = async (key) => {
    f.calls.push(['post', key]);
    return new Promise((resolve) => { finish = resolve; });
  };
  const controller = f.controller();
  await controller.initialize();
  const first = controller.submit(recipients);
  await assert.rejects(controller.submit(recipients), /already being checked/);
  finish(batch);
  await first;
  assert.equal(f.calls.filter(([operation]) => operation === 'post').length, 1);
});

for (const [status, code, retained] of [
  [409, 'insufficient_funds', false], [422, 'invalid_request', false],
  [409, 'idempotency_conflict', true], [500, 'service_unavailable', true],
  [503, 'airtime_network_unavailable', false], [503, 'airtime_unavailable', false],
  [503, 'restore_review_required', false], [503, 'service_unavailable', true],
  [408, 'timeout', true], [502, 'invalid_request', true],
]) {
  test(`submission error ${status}/${code} ${retained ? 'retains' : 'clears'} recovery identity`, async () => {
    const f = fixture();
    f.api.createBatch = async () => { throw new ApiError('Rejected', status, code); };
    const controller = f.controller();
    await controller.initialize();
    await assert.rejects(controller.submit(recipients));
    assert.equal(controller.pending !== null, retained);
    assert.equal((await f.store.load()) !== null, retained);
  });
}

test('failed cleanup retains identity and blocks a new batch until durable recovery succeeds', async () => {
  const f = fixture();
  const clear = f.store.clear;
  f.store.clear = async () => { throw new Error('storage unavailable'); };
  const controller = f.controller();
  await controller.initialize();
  assert.equal(await controller.submit(recipients), batch);
  assert.ok(controller.pending);
  assert.ok(controller.storageWarning);
  await assert.rejects(controller.submit(recipients), /previous submission/);
  f.store.clear = clear;
  assert.equal(await controller.recover(), batch);
  assert.equal(controller.pending, null);
  assert.equal(controller.storageWarning, null);
});

test('failed recovery storage loading cannot silently authorize a new submission', async () => {
  const f = fixture();
  f.store.load = async () => { throw new Error('corrupt recovery data'); };
  const controller = f.controller();
  await assert.rejects(controller.initialize());
  await assert.rejects(controller.submit(recipients), /not ready/);
  assert.equal(f.calls.length, 0);
});

test('failed PIN authorization of a fresh request cannot dispatch or strand its journal', async () => {
  const f = fixture();
  const controller = f.controller();
  await controller.initialize();
  await assert.rejects(controller.submit(recipients, async () => { throw new ApiError('Incorrect PIN', 403, 'invalid_pin'); }), /Incorrect PIN/);
  assert.deepEqual(f.calls.map(([operation]) => operation), ['save', 'clear']);
  assert.equal(controller.pending, null);
});

test('an uncertain original survives failed authorization of an explicit retry', async () => {
  const f = fixture();
  f.api.createBatch = async () => { throw new ApiError('Timed out', 0, 'connection_error'); };
  const controller = f.controller();
  await controller.initialize();
  await assert.rejects(controller.submit(recipients, async () => 'proof'));
  const key = controller.pending.key;
  await assert.rejects(controller.retry(async () => { throw new ApiError('Incorrect PIN', 403, 'invalid_pin'); }));
  assert.equal(controller.pending.key, key);
  assert.equal((await f.store.load()).key, key);
});

test('authorization binds the persisted payload and is forwarded to dispatch', async () => {
  const f = fixture();
  f.api.createBatch = async (key, people, proof) => {
    assert.equal(key, (await f.store.load()).key);
    assert.deepEqual(people, recipients);
    assert.equal(proof, 'server-confirmation');
    return batch;
  };
  const controller = f.controller();
  await controller.initialize();
  await controller.submit(recipients, async (record) => {
    assert.deepEqual(await f.store.load(), record);
    return 'server-confirmation';
  });
});
