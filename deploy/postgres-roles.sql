-- Run once as the database owner after migrations. Supply passwords outside
-- this file through your database secret manager; never commit them here.
-- Connect the API and worker as fundme_runtime. Run migrations as the owner.
-- On Render, use fundme.hosting migrate for idempotent provisioning instead.
CREATE ROLE fundme_runtime LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS;
REVOKE CREATE, TEMPORARY ON DATABASE fundme FROM PUBLIC;
GRANT CONNECT ON DATABASE fundme TO fundme_runtime;
GRANT USAGE ON SCHEMA public TO fundme_runtime;
-- Grant normal application access first, then remove mutation rights on protected financial records.
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO fundme_runtime;
REVOKE ALL ON schema_migrations FROM fundme_runtime;
GRANT SELECT ON schema_migrations TO fundme_runtime;
-- Restore/audit gates are operator-owned. Runtime services may only inspect them.
REVOKE INSERT, UPDATE, DELETE ON operational_flags FROM fundme_runtime;
-- Financial evidence cannot be changed or deleted even if application SQL errs.
REVOKE UPDATE, DELETE ON ledger_entries, ledger_postings, provider_events,
    verified_deposits, webhook_inbox FROM fundme_runtime;
REVOKE CREATE ON SCHEMA public FROM PUBLIC;
