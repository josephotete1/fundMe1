-- PostgreSQL financial migration corresponding to SQLite schema 4.
ALTER TABLE wallets ADD COLUMN provider_mode TEXT NOT NULL DEFAULT 'live'
    CHECK(provider_mode IN ('local', 'test', 'live'));
UPDATE wallets SET provider_mode='local' WHERE is_test=1;
ALTER TABLE ledger_entries DROP CONSTRAINT ledger_entries_kind_check;
ALTER TABLE ledger_entries DROP CONSTRAINT ledger_entries_check;
ALTER TABLE ledger_entries ADD CONSTRAINT ledger_entries_kind_check
    CHECK (kind IN ('demo_credit', 'deposit_credit', 'airtime_debit'));
ALTER TABLE ledger_entries ADD CONSTRAINT ledger_entries_check
    CHECK ((kind IN ('demo_credit', 'deposit_credit') AND amount_minor > 0)
        OR (kind='airtime_debit' AND amount_minor < 0));
-- Record both sides of a ledger entry. The wallet and its counterparty carry opposite amounts.
CREATE TABLE ledger_postings (
    entry_id TEXT NOT NULL REFERENCES ledger_entries(id),
    account_code TEXT NOT NULL,
    amount_minor BIGINT NOT NULL CHECK (amount_minor != 0),
    PRIMARY KEY(entry_id, account_code)
);
INSERT INTO ledger_postings SELECT id, 'wallet:' || wallet_id, amount_minor FROM ledger_entries;
INSERT INTO ledger_postings SELECT id,
    CASE kind WHEN 'demo_credit' THEN 'test:issuance'
              WHEN 'deposit_credit' THEN 'provider:flutterwave:collections'
              ELSE 'provider:airtime:clearing' END, -amount_minor FROM ledger_entries;

-- A deposit starts here while checkout is being prepared. Its reference follows it through verification.
CREATE TABLE funding_intents (
    id TEXT PRIMARY KEY,
    wallet_id TEXT NOT NULL REFERENCES wallets(id),
    idempotency_key TEXT NOT NULL,
    provider TEXT NOT NULL,
    reference TEXT NOT NULL UNIQUE,
    amount_minor BIGINT NOT NULL CHECK(amount_minor > 0),
    currency TEXT NOT NULL CHECK(currency='NGN'),
    email TEXT NOT NULL,
    status TEXT NOT NULL CHECK(status IN ('created', 'pending', 'credited', 'review')),
    checkout_url TEXT,
    provider_transaction_id TEXT,
    created_at TEXT NOT NULL,
    credited_at TEXT,
    UNIQUE(wallet_id, idempotency_key),
    UNIQUE(provider, provider_transaction_id)
);
CREATE INDEX funding_wallet_cursor ON funding_intents(wallet_id, created_at DESC, id DESC);
-- Tie the provider transaction to its funding request and ledger entry to prevent double credit.
CREATE TABLE verified_deposits (
    provider TEXT NOT NULL,
    transaction_id TEXT NOT NULL,
    funding_id TEXT NOT NULL UNIQUE REFERENCES funding_intents(id),
    ledger_entry_id TEXT NOT NULL UNIQUE REFERENCES ledger_entries(id),
    reference TEXT NOT NULL UNIQUE,
    amount_minor BIGINT NOT NULL CHECK(amount_minor > 0),
    evidence_hash TEXT NOT NULL,
    verified_at TEXT NOT NULL,
    PRIMARY KEY(provider, transaction_id)
);

-- Remember the outgoing reference so the worker can check an earlier airtime attempt.
CREATE TABLE provider_dispatches (
    recharge_id TEXT PRIMARY KEY REFERENCES recharges(id),
    provider TEXT NOT NULL,
    reference TEXT NOT NULL UNIQUE,
    started_at TEXT,
    checked_at TEXT,
    evidence_hash TEXT
);
-- Store queued work with its retry time and lease so another worker can resume after a restart.
CREATE TABLE jobs (
    id TEXT PRIMARY KEY,
    kind TEXT NOT NULL,
    aggregate_id TEXT NOT NULL,
    dedupe_key TEXT NOT NULL UNIQUE,
    payload TEXT NOT NULL DEFAULT '{}',
    status TEXT NOT NULL DEFAULT 'ready' CHECK(status IN ('ready', 'running', 'done', 'review')),
    attempts BIGINT NOT NULL DEFAULT 0,
    available_at BIGINT NOT NULL,
    lease_until BIGINT,
    lease_token TEXT,
    last_error TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX jobs_claim ON jobs(status, available_at, lease_until);
-- Persist incoming provider events for the worker before acknowledging their delivery.
CREATE TABLE webhook_inbox (
    id TEXT PRIMARY KEY,
    provider TEXT NOT NULL,
    event_key TEXT NOT NULL,
    event_type TEXT NOT NULL,
    payload TEXT NOT NULL,
    body_hash TEXT NOT NULL,
    received_at TEXT NOT NULL,
    UNIQUE(provider, event_key)
);
-- The readiness check reads the latest timestamp to see whether a worker is active.
CREATE TABLE worker_heartbeats (
    name TEXT PRIMARY KEY,
    seen_at BIGINT NOT NULL
);
-- Store the public key used to verify signatures made by an enrolled device.
CREATE TABLE biometric_keys (
    account_id TEXT NOT NULL,
    device_id TEXT NOT NULL,
    key_id TEXT NOT NULL UNIQUE,
    public_key_pem TEXT NOT NULL,
    enrolled_at TEXT NOT NULL,
    revoked_at TEXT,
    PRIMARY KEY(account_id, device_id),
    FOREIGN KEY(account_id, device_id) REFERENCES devices(account_id, device_id)
);
-- Bind a one-time signing challenge to the account and the intended purchase.
CREATE TABLE biometric_challenges (
    id TEXT PRIMARY KEY,
    account_id TEXT NOT NULL,
    device_id TEXT NOT NULL,
    key_id TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    payload TEXT NOT NULL,
    expires_at BIGINT NOT NULL,
    consumed BIGINT NOT NULL DEFAULT 0,
    FOREIGN KEY(account_id, device_id) REFERENCES devices(account_id, device_id)
);
-- Associate push delivery addresses with devices so revoking a device can stop its messages.
CREATE TABLE push_tokens (
    token_hash TEXT PRIMARY KEY,
    account_id TEXT NOT NULL,
    device_id TEXT NOT NULL,
    token TEXT NOT NULL,
    updated_at TEXT NOT NULL,
    revoked_at TEXT,
    FOREIGN KEY(account_id, device_id) REFERENCES devices(account_id, device_id)
);
-- Track dispatch and receipt separately for each notification and destination token.
CREATE TABLE push_deliveries (
    notification_id TEXT NOT NULL REFERENCES notifications(id),
    token_hash TEXT NOT NULL REFERENCES push_tokens(token_hash),
    ticket_id TEXT,
    status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending', 'sent', 'delivered', 'failed')),
    error_code TEXT,
    PRIMARY KEY(notification_id, token_hash)
);
CREATE OR REPLACE FUNCTION create_balanced_postings() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (NEW.kind='demo_credit' AND (SELECT is_test FROM wallets WHERE id=NEW.wallet_id)=0)
        OR (NEW.kind='deposit_credit' AND (SELECT provider_mode FROM wallets WHERE id=NEW.wallet_id)='local') THEN
        RAISE EXCEPTION 'Wallet funding mode mismatch.';
    END IF;
    INSERT INTO ledger_postings VALUES (NEW.id, 'wallet:' || NEW.wallet_id, NEW.amount_minor);
    INSERT INTO ledger_postings VALUES (NEW.id,
        CASE NEW.kind WHEN 'demo_credit' THEN 'test:issuance'
            WHEN 'deposit_credit' THEN 'provider:flutterwave:collections'
            ELSE 'provider:airtime:clearing' END, -NEW.amount_minor);
    RETURN NEW;
END;
$$;
CREATE TRIGGER ledger_balanced_postings AFTER INSERT ON ledger_entries
    FOR EACH ROW EXECUTE FUNCTION create_balanced_postings();
CREATE TRIGGER ledger_postings_immutable BEFORE UPDATE OR DELETE ON ledger_postings
    FOR EACH ROW EXECUTE FUNCTION forbid_financial_mutation();
CREATE TRIGGER verified_deposits_immutable BEFORE UPDATE OR DELETE ON verified_deposits
    FOR EACH ROW EXECUTE FUNCTION forbid_financial_mutation();
CREATE TRIGGER webhook_inbox_immutable BEFORE UPDATE OR DELETE ON webhook_inbox
    FOR EACH ROW EXECUTE FUNCTION forbid_financial_mutation();
