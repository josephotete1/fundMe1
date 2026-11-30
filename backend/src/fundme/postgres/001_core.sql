-- PostgreSQL baseline corresponding to SQLite schema 3. Money uses BIGINT.
-- Each wallet has a stable ID that ties its purchases, reservations and ledger entries together.
CREATE TABLE IF NOT EXISTS wallets (
    id TEXT PRIMARY KEY,
    currency TEXT NOT NULL CHECK (currency = 'NGN'),
    created_at TEXT NOT NULL
);

-- Each signed amount is an accounting event in kobo. Summing these rows gives the ledger balance.
CREATE TABLE IF NOT EXISTS ledger_entries (
    id TEXT PRIMARY KEY,
    wallet_id TEXT NOT NULL REFERENCES wallets(id),
    kind TEXT NOT NULL CHECK (kind IN ('demo_credit', 'airtime_debit')),
    amount_minor BIGINT NOT NULL ,
    reference TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    CHECK ((kind = 'demo_credit' AND amount_minor > 0)
        OR (kind = 'airtime_debit' AND amount_minor < 0))
);
CREATE INDEX IF NOT EXISTS ledger_wallet ON ledger_entries(wallet_id);


-- A request key identifies one submission even if the client sends the same request twice.
CREATE TABLE IF NOT EXISTS batches (
    id TEXT PRIMARY KEY,
    wallet_id TEXT NOT NULL REFERENCES wallets(id),
    idempotency_key TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    total_minor BIGINT NOT NULL CHECK (total_minor > 0),
    created_at TEXT NOT NULL,
    UNIQUE (wallet_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS batches_wallet ON batches(wallet_id, created_at);

-- Keep one row per phone number so a batch can contain both successful and failed deliveries.
CREATE TABLE IF NOT EXISTS recharges (
    id TEXT PRIMARY KEY,
    batch_id TEXT NOT NULL REFERENCES batches(id),
    position BIGINT NOT NULL CHECK (position >= 0),
    phone_number TEXT NOT NULL,
    name TEXT NOT NULL,
    network TEXT NOT NULL CHECK (network IN ('MTN', 'AIRTEL', 'GLO', '9MOBILE')),
    amount_minor BIGINT NOT NULL CHECK (amount_minor > 0),
    status TEXT NOT NULL CHECK (status IN ('pending', 'successful', 'failed')),
    created_at TEXT NOT NULL,
    completed_at TEXT,
    UNIQUE (batch_id, phone_number),
    UNIQUE (batch_id, position),
    CHECK ((status = 'pending' AND completed_at IS NULL)
        OR (status != 'pending' AND completed_at IS NOT NULL))
);

-- An active reservation reduces spendable funds while an airtime delivery is pending.
CREATE TABLE IF NOT EXISTS reservations (
    recharge_id TEXT PRIMARY KEY REFERENCES recharges(id),
    wallet_id TEXT NOT NULL REFERENCES wallets(id),
    amount_minor BIGINT NOT NULL CHECK (amount_minor > 0),
    status TEXT NOT NULL CHECK (status IN ('active', 'captured', 'released')),
    created_at TEXT NOT NULL,
    resolved_at TEXT,
    CHECK ((status = 'active' AND resolved_at IS NULL)
        OR (status != 'active' AND resolved_at IS NOT NULL))
);
CREATE INDEX IF NOT EXISTS reservations_wallet ON reservations(wallet_id, status);

-- Keep the evidence used to decide how each reported recharge outcome affects the wallet.
CREATE TABLE IF NOT EXISTS provider_events (
    provider TEXT NOT NULL,
    event_id TEXT NOT NULL,
    recharge_id TEXT NOT NULL REFERENCES recharges(id),
    outcome TEXT NOT NULL CHECK (outcome IN ('pending', 'successful', 'failed')),
    disposition TEXT NOT NULL CHECK (disposition IN ('applied', 'ignored', 'rejected')),
    previous_status TEXT NOT NULL,
    resulting_status TEXT NOT NULL,
    received_at TEXT NOT NULL,
    PRIMARY KEY (provider, event_id)
);




-- Account identity and credential hashes are stored separately from sessions on individual devices.
CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY,
    phone_number TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    pin_hash TEXT NOT NULL,
    recovery_hash TEXT NOT NULL,
    active_device_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);
-- Revocation records when a device lost authority to act for this account.
CREATE TABLE IF NOT EXISTS devices (
    account_id TEXT NOT NULL REFERENCES accounts(id),
    device_id TEXT NOT NULL,
    name TEXT NOT NULL,
    authorized_at TEXT NOT NULL,
    revoked_at TEXT,
    PRIMARY KEY (account_id, device_id)
);
-- Look up a session by its token hash and check expiry and revocation before accepting it.
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(id),
    device_id TEXT NOT NULL,
    expires_at BIGINT NOT NULL,
    revoked_at TEXT,
    FOREIGN KEY (account_id, device_id) REFERENCES devices(account_id, device_id)
);
-- A challenge ties a code to one purpose and records expiry, attempts and consumption.
CREATE TABLE IF NOT EXISTS otp_challenges (
    id TEXT PRIMARY KEY,
    phone_number TEXT NOT NULL,
    purpose TEXT NOT NULL CHECK(purpose IN ('register', 'signin', 'recover')),
    code_hash TEXT NOT NULL,
    expires_at BIGINT NOT NULL,
    attempts BIGINT NOT NULL DEFAULT 0,
    consumed BIGINT NOT NULL DEFAULT 0
);
-- Persist rate limits so a process restart cannot reset the number of recent attempts.
CREATE TABLE IF NOT EXISTS auth_limits (
    subject TEXT PRIMARY KEY,
    window_start BIGINT NOT NULL,
    attempts BIGINT NOT NULL
);
-- A short-lived approval is bound to the requested batch and consumed when the batch is created.
CREATE TABLE IF NOT EXISTS confirmations (
    token_hash TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(id),
    device_id TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    expires_at BIGINT NOT NULL,
    consumed BIGINT NOT NULL DEFAULT 0
);

ALTER TABLE wallets ADD COLUMN is_test BIGINT NOT NULL DEFAULT 1 CHECK (is_test IN (0, 1));
UPDATE wallets SET is_test = CASE WHEN EXISTS (
    SELECT 1 FROM ledger_entries WHERE wallet_id = wallets.id AND kind = 'demo_credit'
) THEN 1 ELSE 0 END;

-- Keep the notification threshold and settings per wallet so they survive a device change.
CREATE TABLE wallet_preferences (
    wallet_id TEXT PRIMARY KEY REFERENCES wallets(id),
    low_balance_threshold_minor BIGINT NOT NULL DEFAULT 0
        CHECK (low_balance_threshold_minor >= 0),
    low_balance_armed BIGINT NOT NULL DEFAULT 0 CHECK (low_balance_armed IN (0, 1)),
    notifications_enabled BIGINT NOT NULL DEFAULT 1 CHECK (notifications_enabled IN (0, 1)),
    updated_at TEXT NOT NULL
);
INSERT INTO wallet_preferences (wallet_id, updated_at) SELECT id, created_at FROM wallets;

-- A unique notification key lets the service record a financial event only once for this wallet.
CREATE TABLE notifications (
    id TEXT PRIMARY KEY,
    wallet_id TEXT NOT NULL REFERENCES wallets(id),
    kind TEXT NOT NULL CHECK (kind IN ('batch_final', 'low_balance')),
    batch_id TEXT REFERENCES batches(id),
    successful_count BIGINT NOT NULL DEFAULT 0 CHECK (successful_count >= 0),
    failed_count BIGINT NOT NULL DEFAULT 0 CHECK (failed_count >= 0),
    created_at TEXT NOT NULL,
    read_at TEXT,
    dedupe_key TEXT NOT NULL,
    UNIQUE(wallet_id, dedupe_key)
);
CREATE INDEX notifications_wallet ON notifications(wallet_id, created_at DESC, id DESC);
CREATE INDEX history_cursor ON batches(wallet_id, created_at DESC, id DESC);

CREATE OR REPLACE FUNCTION forbid_financial_mutation() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'Financial evidence is immutable.';
END;
$$;
CREATE TRIGGER ledger_entries_immutable BEFORE UPDATE OR DELETE ON ledger_entries
    FOR EACH ROW EXECUTE FUNCTION forbid_financial_mutation();
CREATE TRIGGER provider_events_immutable BEFORE UPDATE OR DELETE ON provider_events
    FOR EACH ROW EXECUTE FUNCTION forbid_financial_mutation();
