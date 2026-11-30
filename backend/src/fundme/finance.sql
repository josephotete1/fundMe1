-- The v3 ledger has no inbound foreign keys. Expand its credit constraint
-- transactionally, preserving every existing entry and its immutable reference.
CREATE TABLE ledger_entries_v4 (
    id TEXT PRIMARY KEY,
    wallet_id TEXT NOT NULL REFERENCES wallets(id),
    kind TEXT NOT NULL CHECK (kind IN ('demo_credit', 'deposit_credit', 'airtime_debit')),
    amount_minor INTEGER NOT NULL CHECK (typeof(amount_minor) = 'integer'),
    reference TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    CHECK ((kind IN ('demo_credit', 'deposit_credit') AND amount_minor > 0)
        OR (kind = 'airtime_debit' AND amount_minor < 0))
);
INSERT INTO ledger_entries_v4 SELECT * FROM ledger_entries;
DROP TABLE ledger_entries;
ALTER TABLE ledger_entries_v4 RENAME TO ledger_entries;
CREATE INDEX ledger_wallet ON ledger_entries(wallet_id);
CREATE TRIGGER ledger_no_update BEFORE UPDATE ON ledger_entries BEGIN
    SELECT RAISE(ABORT, 'Ledger entries are immutable.');
END;
CREATE TRIGGER ledger_no_delete BEFORE DELETE ON ledger_entries BEGIN
    SELECT RAISE(ABORT, 'Ledger entries are immutable.');
END;

-- Record both sides of a ledger entry. The wallet and its counterparty carry opposite amounts.
CREATE TABLE ledger_postings (
    entry_id TEXT NOT NULL REFERENCES ledger_entries(id),
    account_code TEXT NOT NULL,
    amount_minor INTEGER NOT NULL CHECK (typeof(amount_minor) = 'integer' AND amount_minor != 0),
    PRIMARY KEY(entry_id, account_code)
);
INSERT INTO ledger_postings SELECT id, 'wallet:' || wallet_id, amount_minor FROM ledger_entries;
INSERT INTO ledger_postings SELECT id,
    CASE kind WHEN 'demo_credit' THEN 'test:issuance'
              WHEN 'deposit_credit' THEN 'provider:flutterwave:collections'
              ELSE 'provider:airtime:clearing' END, -amount_minor FROM ledger_entries;
CREATE TRIGGER ledger_balanced_postings AFTER INSERT ON ledger_entries BEGIN
    INSERT INTO ledger_postings VALUES (NEW.id, 'wallet:' || NEW.wallet_id, NEW.amount_minor);
    INSERT INTO ledger_postings VALUES (NEW.id,
        CASE NEW.kind WHEN 'demo_credit' THEN 'test:issuance'
                      WHEN 'deposit_credit' THEN 'provider:flutterwave:collections'
                      ELSE 'provider:airtime:clearing' END, -NEW.amount_minor);
END;
CREATE TRIGGER postings_no_update BEFORE UPDATE ON ledger_postings BEGIN
    SELECT RAISE(ABORT, 'Ledger postings are immutable.');
END;
CREATE TRIGGER postings_no_delete BEFORE DELETE ON ledger_postings BEGIN
    SELECT RAISE(ABORT, 'Ledger postings are immutable.');
END;
CREATE TRIGGER ledger_wallet_mode BEFORE INSERT ON ledger_entries BEGIN
    SELECT CASE WHEN (NEW.kind='demo_credit' AND
        (SELECT is_test FROM wallets WHERE id=NEW.wallet_id)=0) OR
        (NEW.kind='deposit_credit' AND (SELECT is_test FROM wallets WHERE id=NEW.wallet_id)=1)
        THEN RAISE(ABORT, 'Wallet funding mode mismatch.') END;
END;

-- A deposit starts here while checkout is being prepared. Its reference follows it through verification.
CREATE TABLE funding_intents (
    id TEXT PRIMARY KEY,
    wallet_id TEXT NOT NULL REFERENCES wallets(id),
    idempotency_key TEXT NOT NULL,
    provider TEXT NOT NULL,
    reference TEXT NOT NULL UNIQUE,
    amount_minor INTEGER NOT NULL CHECK(amount_minor > 0),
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
    amount_minor INTEGER NOT NULL CHECK(amount_minor > 0),
    evidence_hash TEXT NOT NULL,
    verified_at TEXT NOT NULL,
    PRIMARY KEY(provider, transaction_id)
);
CREATE TRIGGER deposits_no_update BEFORE UPDATE ON verified_deposits BEGIN
    SELECT RAISE(ABORT, 'Verified deposits are immutable.');
END;
CREATE TRIGGER deposits_no_delete BEFORE DELETE ON verified_deposits BEGIN
    SELECT RAISE(ABORT, 'Verified deposits are immutable.');
END;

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
    attempts INTEGER NOT NULL DEFAULT 0,
    available_at INTEGER NOT NULL,
    lease_until INTEGER,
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
CREATE TRIGGER webhooks_no_update BEFORE UPDATE ON webhook_inbox BEGIN
    SELECT RAISE(ABORT, 'Webhook evidence is immutable.');
END;
CREATE TRIGGER webhooks_no_delete BEFORE DELETE ON webhook_inbox BEGIN
    SELECT RAISE(ABORT, 'Webhook evidence is immutable.');
END;
-- The readiness check reads the latest timestamp to see whether a worker is active.
CREATE TABLE worker_heartbeats (
    name TEXT PRIMARY KEY,
    seen_at INTEGER NOT NULL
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
    expires_at INTEGER NOT NULL,
    consumed INTEGER NOT NULL DEFAULT 0,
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
PRAGMA user_version = 4;
