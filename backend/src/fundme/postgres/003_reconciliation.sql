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
