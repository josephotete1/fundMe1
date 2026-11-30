-- Persist the restore hold so restarting the app does not accidentally resume financial work.
CREATE TABLE operational_flags (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE TRIGGER wallet_mode_immutable BEFORE UPDATE OF is_test, provider_mode ON wallets BEGIN
    SELECT CASE WHEN NEW.is_test != OLD.is_test OR NEW.provider_mode != OLD.provider_mode
        THEN RAISE(ABORT, 'Wallet funding modes cannot change.') END;
END;
PRAGMA user_version = 6;
