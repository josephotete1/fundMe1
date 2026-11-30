# Persistence and operations

fundMe supports PostgreSQL for production and SQLite for local development. The current logical schema is version 7; PostgreSQL records six ordered migrations in `schema_migrations`. These commands are implemented and covered by integration tests. The templates have not been deployed on a production host.

## Migrations and database ownership

SQLite migrations are `schema.sql`, `auth.sql`, `activity.sql`, `finance.sql`, `provider_modes.sql`, `restore_guard.sql` and `email_auth.sql`. PostgreSQL migrations are in [backend/src/fundme/postgres](../backend/src/fundme/postgres). Version checking and DDL run under a database writer lock; unknown newer schemas are refused. Existing accounts, credits and reservations are preserved. Email fields remain null on old accounts; the migration does not claim to have verified an address.

Production runtime only checks the schema. The [free Render startup](render.md) runs the owner migration automatically before starting its restricted API/worker processes. For manually managed hosts, run migrations separately with the database owner, then start API and worker services using the restricted runtime role:

```sh
venv/bin/python -m fundme.operations migrate
venv/bin/python -m fundme.operations verify-store
```

These commands use the loaded `FUNDME_DATABASE_URL` or `FUNDME_DATABASE_PATH`. Provider settings and other environment values must be valid too. Use [postgres-roles.sql](../deploy/postgres-roles.sql) to provision the runtime role after migrations, substituting the actual database name and supplying passwords privately. The owner must be a separate identity. Reapply required grants for tables introduced by later migrations. Runtime cannot run DDL, alter migration records, modify/delete immutable financial evidence, or clear operator restore gates.

Before an upgrade, retain a consistent backup and test migrations on a copy. There is no destructive down-migration. A rollback needs the matching application/schema and reconciliation of financial activity since the snapshot.

PostgreSQL uses repeatable-read read snapshots and an application-wide transaction advisory lock for writes. Provider HTTP calls run outside transactions. This preserves financial ordering across processes but limits write throughput; measure capacity on the selected host before scaling.

## Verify, export and import

`verify-store` checks nonnegative available funds, reservation/status consistency, successful debit ownership/amounts, batch totals, permitted sample credits, balanced two-sided postings, and verified deposit links. It verifies internal accounting; provider settlement and fee statements need separate reconciliation.

Portable backups include accounts, immutable evidence, reservations, jobs, inboxes, preferences and device records. They use a consistent transaction, gzip JSON-lines, row counts and a SHA256 manifest. Import accepts logical schemas 6 and 7 into an empty migrated database. A version-6 import supplies null email fields while validating the original checksum and row counts:

```sh
venv/bin/python -m fundme.operations export --destination /secure/backups/fundme-001.jsonl.gz
```

For restore, point the environment to a **new empty database**, run migrations, then import:

```sh
venv/bin/python -m fundme.operations migrate
venv/bin/python -m fundme.operations import --source /secure/backups/fundme-001.jsonl.gz
venv/bin/python -m fundme.operations verify-store
```

Import is atomic, refuses a populated target, validates columns/checksum/counts and regenerates balanced postings through ledger triggers. Files are created exclusively with mode `0600`. Gzip and checksums do not encrypt or authenticate a backup; use encrypted access-controlled off-host storage, retention and monitored restore drills. Choose backup frequency and recovery-time/data-loss targets with the hosting decision.

SQLite-specific copies use the online backup API, including committed WAL pages:

```sh
venv/bin/python -m fundme.operations verify --database backend/data/fundme.sqlite3
venv/bin/python -m fundme.operations backup --source backend/data/fundme.sqlite3 --destination /tmp/fundme-backup-001.sqlite3
venv/bin/python -m fundme.operations restore --source /tmp/fundme-backup-001.sqlite3 --destination /tmp/fundme-restored-001.sqlite3
```

Choose new filenames. Neither copy command overwrites a destination. Copying only a live `.sqlite3` file is insufficient. Current SQLite backup/verify commands expect schema 7. Restore also accepts schema 6: it verifies the copied data, migrates only the new destination, audits it again, and applies the restore hold. The retained source is never migrated. Use the old release's compatible tools for earlier schemas. `/tmp` is not retained backup storage.

## Restore hold and provider reconciliation

Both supported restore paths set `restore_review=required`, reset expired job leases and mark all restored dispatches as possibly sent. New funding and batches stay blocked. Old airtime dispatches remain verification-only even after review; restoring a snapshot never authorizes another provider purchase.

For a managed PostgreSQL snapshot or physical restore performed outside these tools, run the following **before starting application services** with the environment pointing at the restored store:

```sh
venv/bin/python -m fundme.operations prepare-restored-store
```

Preserve the pre-incident store, stop its writers/worker, and reconcile provider activity after the backup cutoff. Review every restored pending dispatch by its original reference. A missing provider response is not a failed purchase. Rebuild missing post-snapshot evidence using the documented provider verification flow; do not edit ledger balances or blindly resubmit purchases.

Inspect unresolved `reconciliation_alerts`, `jobs` in `review`, and old pending reservations. Keep mismatched amounts, duplicate transactions, reversals and disputes open until the provider confirms their disposition. The worker verifies delayed events; it does not implement a complete merchant settlement/refund accounting workflow.

After the operator has reconciled the restored store, use owner credentials to acknowledge the review:

```sh
venv/bin/python -m fundme.operations complete-restore-review --acknowledge-provider-reconciliation
```

This runs the financial audit and releases the global restore hold. It does not resolve dispute alerts or resend restored purchases. Confirm readiness and representative balances before admitting traffic.

## Monitoring

| Endpoint | Purpose |
| --- | --- |
| `/health` | Process liveness |
| `/health/database` | Database/schema availability for hosting health checks, independent of worker restarts and financial restore holds |
| `/health/ready` | Database/schema, operator restore gates, and a recent worker heartbeat when provider/push work is enabled |
| `/metrics` | Protected request/latency, job states, worker heartbeat age, oldest pending recharge and unresolved review alerts |

Configure `FUNDME_METRICS_TOKEN`; scraping requires a bearer token. The Caddy template blocks `/metrics` publicly, so scrape its private API endpoint. Render serves the endpoint with bearer authentication. Labels use route templates, not account or phone identifiers. API responses use request IDs and `Cache-Control: no-store`; successful exported static assets can be cached immutably.

[Prometheus rules](../deploy/prometheus-alerts.yml) cover worker inactivity, review alerts, delayed airtime and API errors. Configure real alert destinations, readiness/liveness probing, disk/database capacity, backup failures and periodic `verify-store` checks on the selected host. No external alert destination or backup schedule is activated here.

Use one API process per service/container for the current in-process request metrics. Scale by separately scraped instances if needed. Database-backed job metrics reflect the shared store.

## HTTPS and deployment

The selected managed-hosting configuration is [Render](render.md), with [render.yaml](../render.yaml) and `python -m fundme.hosting` launchers. It serves the browser app and API at one origin, applies migrations before web deployment, and gives the API/worker restricted credentials. The worker has no owner URL. Live funding is enabled by the Blueprint after the required merchant and email values are supplied. Termii is disabled. No managed service has been provisioned.

For Render Free, use the [native deployment guide](render.md); no system services, Docker or local administrator permissions are needed. The following templates are alternatives for a separately managed server: [Caddyfile](../deploy/Caddyfile), [API service](../deploy/fundme-api.service), [worker service](../deploy/fundme-worker.service), [container file](../deploy/Dockerfile) and [production environment](../deploy/api.env.example). That layout assumes code/venv at `/opt/fundme`, web assets at `/srv/fundme/web`, and private environment files at `/etc/fundme`. Runtime secrets must remain outside source control.

The systemd API binds loopback and trusts only the local proxy's forwarded headers. Caddy serves one origin, issues HTTPS certificates, adds security headers, blocks the simulator/metrics publicly, and caches versioned assets only. Set `FUNDME_DOMAIN` and provision DNS before certificate issuance. Build the web bundle with `EXPO_PUBLIC_API_URL=https://YOUR_HOST`.

Production requires PostgreSQL, live provider mode, private authentication/metrics secrets, verification delivery, HTTPS browser origins and a merchant account ID when payments are enabled. The templates configure Resend; email requires a private API key and verified sender. Public remote PostgreSQL requires `sslmode=verify-full` and a trusted CA. The explicit Render private-network mode instead requires `sslmode=require` because Render uses self-signed internal certificates; external database access is blocked by the Blueprint. Sample funds and fixed OTPs are rejected, and live provider processing cannot be enabled in development/test mode. Leave airtime disabled until Bills access and mappings pass acceptance.

On the target host, validate Caddy and systemd configuration, apply migrations/grants, start the worker and API, check readiness privately and through HTTPS, and run [Flutterwave acceptance](flutterwave.md). Review proxy trust explicitly when using containers; the Docker entrypoint disables forwarded headers by default. The Docker image has not been built in this workspace.

Release ownership must include incident response, provider support, backups, credential rotation, settlement reconciliation and rollback. None of these templates constitutes a live deployment.
