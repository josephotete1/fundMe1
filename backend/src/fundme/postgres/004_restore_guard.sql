-- Persist the restore hold so restarting the app does not accidentally resume financial work.
CREATE TABLE operational_flags (
    name TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE OR REPLACE FUNCTION forbid_wallet_mode_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF NEW.is_test != OLD.is_test OR NEW.provider_mode != OLD.provider_mode THEN
        RAISE EXCEPTION 'Wallet funding modes cannot change.';
    END IF;
    RETURN NEW;
END;
$$;
CREATE TRIGGER wallet_mode_immutable BEFORE UPDATE ON wallets
    FOR EACH ROW EXECUTE FUNCTION forbid_wallet_mode_change();
