-- Explicitly separate local sample balances, provider sandbox funds, and live money.
ALTER TABLE wallets ADD COLUMN provider_mode TEXT NOT NULL DEFAULT 'live'
    CHECK(provider_mode IN ('local', 'test', 'live'));
UPDATE wallets SET provider_mode='local' WHERE is_test=1;
DROP TRIGGER ledger_wallet_mode;
CREATE TRIGGER ledger_wallet_mode BEFORE INSERT ON ledger_entries BEGIN
    SELECT CASE WHEN (NEW.kind='demo_credit' AND
        (SELECT provider_mode FROM wallets WHERE id=NEW.wallet_id)!='local') OR
        (NEW.kind='deposit_credit' AND (SELECT provider_mode FROM wallets WHERE id=NEW.wallet_id)='local')
        THEN RAISE(ABORT, 'Wallet funding mode mismatch.') END;
END;
ALTER TABLE provider_dispatches ADD COLUMN provider_reference TEXT;
-- Track evidence that needs human review before a financial discrepancy can be resolved.
CREATE TABLE reconciliation_alerts (
    id TEXT PRIMARY KEY,
    dedupe_key TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL,
    aggregate_id TEXT NOT NULL,
    details TEXT NOT NULL,
    created_at TEXT NOT NULL,
    resolved_at TEXT
);
PRAGMA user_version = 5;
