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
    amount_minor INTEGER NOT NULL CHECK (typeof(amount_minor) = 'integer'),
    reference TEXT NOT NULL UNIQUE,
    created_at TEXT NOT NULL,
    CHECK ((kind = 'demo_credit' AND amount_minor > 0)
        OR (kind = 'airtime_debit' AND amount_minor < 0))
);
CREATE INDEX IF NOT EXISTS ledger_wallet ON ledger_entries(wallet_id);

CREATE TRIGGER IF NOT EXISTS ledger_no_update
BEFORE UPDATE ON ledger_entries BEGIN
    SELECT RAISE(ABORT, 'Ledger entries are immutable.');
END;
CREATE TRIGGER IF NOT EXISTS ledger_no_delete
BEFORE DELETE ON ledger_entries BEGIN
    SELECT RAISE(ABORT, 'Ledger entries are immutable.');
END;

-- A request key identifies one submission even if the client sends the same request twice.
CREATE TABLE IF NOT EXISTS batches (
    id TEXT PRIMARY KEY,
    wallet_id TEXT NOT NULL REFERENCES wallets(id),
    idempotency_key TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    total_minor INTEGER NOT NULL CHECK (total_minor > 0),
    created_at TEXT NOT NULL,
    UNIQUE (wallet_id, idempotency_key)
);
CREATE INDEX IF NOT EXISTS batches_wallet ON batches(wallet_id, created_at);

-- Keep one row per phone number so a batch can contain both successful and failed deliveries.
CREATE TABLE IF NOT EXISTS recharges (
    id TEXT PRIMARY KEY,
    batch_id TEXT NOT NULL REFERENCES batches(id),
    position INTEGER NOT NULL CHECK (position >= 0),
    phone_number TEXT NOT NULL,
    name TEXT NOT NULL,
    network TEXT NOT NULL CHECK (network IN ('MTN', 'AIRTEL', 'GLO', '9MOBILE')),
    amount_minor INTEGER NOT NULL CHECK (amount_minor > 0),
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
    amount_minor INTEGER NOT NULL CHECK (amount_minor > 0),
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

CREATE TRIGGER IF NOT EXISTS provider_events_no_update
BEFORE UPDATE ON provider_events BEGIN
    SELECT RAISE(ABORT, 'Provider events are immutable.');
END;
CREATE TRIGGER IF NOT EXISTS provider_events_no_delete
BEFORE DELETE ON provider_events BEGIN
    SELECT RAISE(ABORT, 'Provider events are immutable.');
END;

PRAGMA user_version = 1;
