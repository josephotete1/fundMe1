ALTER TABLE wallets ADD COLUMN is_test INTEGER NOT NULL DEFAULT 1 CHECK (is_test IN (0, 1));
UPDATE wallets SET is_test = CASE WHEN EXISTS (
    SELECT 1 FROM ledger_entries WHERE wallet_id = wallets.id AND kind = 'demo_credit'
) THEN 1 ELSE 0 END;

-- Keep the notification threshold and settings per wallet so they survive a device change.
CREATE TABLE wallet_preferences (
    wallet_id TEXT PRIMARY KEY REFERENCES wallets(id),
    low_balance_threshold_minor INTEGER NOT NULL DEFAULT 0
        CHECK (typeof(low_balance_threshold_minor) = 'integer' AND low_balance_threshold_minor >= 0),
    low_balance_armed INTEGER NOT NULL DEFAULT 0 CHECK (low_balance_armed IN (0, 1)),
    notifications_enabled INTEGER NOT NULL DEFAULT 1 CHECK (notifications_enabled IN (0, 1)),
    updated_at TEXT NOT NULL
);
INSERT INTO wallet_preferences (wallet_id, updated_at) SELECT id, created_at FROM wallets;

-- A unique notification key lets the service record a financial event only once for this wallet.
CREATE TABLE notifications (
    id TEXT PRIMARY KEY,
    wallet_id TEXT NOT NULL REFERENCES wallets(id),
    kind TEXT NOT NULL CHECK (kind IN ('batch_final', 'low_balance')),
    batch_id TEXT REFERENCES batches(id),
    successful_count INTEGER NOT NULL DEFAULT 0 CHECK (successful_count >= 0),
    failed_count INTEGER NOT NULL DEFAULT 0 CHECK (failed_count >= 0),
    created_at TEXT NOT NULL,
    read_at TEXT,
    dedupe_key TEXT NOT NULL,
    UNIQUE(wallet_id, dedupe_key)
);
CREATE INDEX notifications_wallet ON notifications(wallet_id, created_at DESC, id DESC);
CREATE INDEX history_cursor ON batches(wallet_id, created_at DESC, id DESC);

PRAGMA user_version = 3;
