-- Bring existing PostgreSQL stores into parity with the SQLite wallet-mode guard.
-- This function runs when an entry is inserted, before the two accounting postings are recorded.
CREATE OR REPLACE FUNCTION create_balanced_postings() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF (NEW.kind='demo_credit' AND (SELECT provider_mode FROM wallets WHERE id=NEW.wallet_id)!='local')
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
