# Development architecture

## Current implementation

fundMe 0.3.0 uses Expo 58, React Native and TypeScript for the client, FastAPI for the Python API, PostgreSQL for live wallets and SQLite schema version 7 for isolated tests. The interface uses native components, vector artwork, bundled Inter fonts and a steel blue, sky blue and AliceBlue palette. For a guided first read, see the [beginner's code walkthrough](code-walkthrough.md).

```text
Android app / web preview
    ├── OTP/PIN account flow and device authorization
    ├── Recipient editor → review → processing/results → history/receipts
    ├── Account/device-scoped encrypted cache and submission journal
    └── API client; no automatic purchase retries
                │
                ▼
FastAPI /v1
    ├── Accounts, sessions, PIN and signed-device batch confirmation
    ├── Atomic wallet reservations and immutable financial records
    ├── Paginated deposits/recharges, preferences, and notifications
    ├── Durable worker → Flutterwave verification/dispatch and Expo push
    └── PostgreSQL/SQLite, migrations, readiness, metrics and backup tools
```

Each account owns its wallet and normal accounts start at zero. Environment-based startup defaults to production. The app uses authenticated `/v1` routes. Simulation routes and sample-wallet startup live in the test fixture. Production requires PostgreSQL, live mode, private secrets, verification delivery and HTTPS configuration. The Render template selects Resend. The self-hosted launcher also accepts authenticated SMTP. [Email delivery](email.md)

The configured Flutterwave v3 adapter supports hosted deposits and approved Nigerian airtime products. A durable worker processes checkout, webhook, verification, dispatch and push jobs. Server verification determines financial effects. Provider contract tests use controlled HTTP responses; no merchant transaction, real airtime or verification email delivery has been validated. See [Flutterwave setup](flutterwave.md) and [email setup](email.md).

## Account security

- OTP challenges expire after five minutes and allow five verification attempts. Codes are HMAC-hashed; requesting a new code invalidates the previous challenge for the same email or phone and purpose.
- Durable request limits allow five codes per normalized email or phone in ten minutes and twenty per client IP per hour. PIN attempts share a five-attempt/five-minute limit across sign-in, unlocking, and sensitive actions.
- Email registration requires a contact phone, but verification proves control of the email only. Email sign-in/recovery binds to that verified address, ignoring a caller-supplied phone. Unknown emails receive a generic challenge response without delivery or a redeemable code. Duplicate email/phone registration cannot merge accounts.
- PINs and recovery codes use Argon2 hashes. Opaque session and confirmation tokens are stored only as hashes on the server.
- Remembered sessions expire after seven days. Non-remembered sessions expire after twelve hours; browser cookies are session cookies and native tokens stay only in memory.
- Registration creates the account and verified email, wallet/preferences, device, session, and optional opening test credit atomically. A storage failure rolls back the whole registration so the challenge can be retried. Production starts at zero; a verified Flutterwave payment supplies the first credit.
- An account permits one active device. Signing in on another device requires explicit replacement; replacement revokes older sessions. Device revocation requires the current PIN.
- Recovery needs both an OTP and the saved recovery code. It replaces the PIN, rotates the recovery code, and revokes previous sessions. Recovery-code replacement uses a fresh OTP plus the existing PIN and returns a new code once. This also handles a lost initial registration response without storing a recoverable plaintext backup code.
- Native remembered session tokens use SecureStore. Browser sessions use an HttpOnly, SameSite Strict cookie; the returned token may also be used in memory and is never persisted in browser storage. HTTPS requests receive Secure cookies. Cookie-authenticated mutations enforce the configured Origin allowlist.
- Batch confirmation requires a server PIN check. The resulting proof expires after 120 seconds and binds account, device, idempotency key, and normalized recipients. Reservation consumes the proof inside its database transaction and rechecks current device/session authorization. An identical previously accepted request returns its original batch without another charge.

The device identifier is an installation identity. Android biometric enrollment requires the current PIN and an enrolled P-256 public key. A single-use server challenge binds account, device, session token hash, normalized batch and expiry. Android signs through a per-use authenticated Keystore CryptoObject; the server verifies the signature before issuing its ordinary bound confirmation. Invalid signatures consume their nonce. Sign-in/recovery/device changes revoke enrollment. The server does not implement remote hardware attestation, and native compilation/device acceptance remain pending.

The live launcher reads `backend/.env` without executing shell code and requires actual email delivery. Direct Uvicorn startup requires environment variables. Missing credentials never trigger terminal-code fallback in production. Automated tests alone may use `FUNDME_TEST_OTP`. Resend requires a private API key and an authorized sender; delivery failures consume the challenge.

## Accounting and migrations

The default database is `backend/data/fundme.sqlite3`; override `FUNDME_DATABASE_PATH` or supply a PostgreSQL `FUNDME_DATABASE_URL`. SQLite has seven migrations through `email_auth.sql`; PostgreSQL has six migrations through `006_email_auth.sql`. Email columns are nullable for old accounts; a case-insensitive unique index prevents duplicate addresses. A writer lock protects version checking and DDL, and newer unknown schemas are refused. Production runtime only checks versions; an owner runs migrations separately. Version-6 logical backups can be imported into an empty current database; older email fields remain unverified. SQLite version-6 restore copies are migrated at the destination only.

The free Render launcher runs migrations and provisions a restricted runtime role before replacing itself with an API/worker supervisor. The two child processes do not receive owner credentials. They stop together on a crash or host shutdown; jobs and wallet records persist in external PostgreSQL through free-service sleep. No Docker, pre-deploy hook or separate paid worker is required. The external database connection verifies certificates using the system trust store. See [Render setup](render.md).

All accounting amounts are integer kobo, including PostgreSQL aggregate values returned through JSON. Balance is the sum of immutable ledger entries; available balance subtracts active reservations. Each entry creates two balanced immutable postings. Verified deposit evidence and credit commit together. Local sample, provider test and live wallet modes are immutable. SQLite uses `BEGIN IMMEDIATE`; PostgreSQL uses a transaction advisory lock to serialize application writers before affordability checks. This currently limits write throughput. An unaffordable batch creates no items or holds, and normalized duplicate recipients are rejected.

A successful verified outcome debits the ledger and captures its hold. Confirmed failure releases the hold; pending outcomes leave it reserved. Duplicate events have one accounting effect. Conflicting final outcomes are retained in the immutable audit trail and refused; delayed pending events cannot undo a final state. A batch stays nonfinal while any recipient remains pending.

`record_verified_outcome` is internal. The simulator exists only in the automated test fixtures. The provider worker only calls it after verbose status proof matches the original recipient, amount, reference and product. It commits a dispatch marker before a purchase POST; after a lost response or crash it queries status/history and never automatically resends a possibly accepted purchase. Jobs use leased ownership and fenced completion. Authenticated webhooks first enter a durable sanitized inbox; they do not credit or debit directly. Reversals/disputes raise review alerts. See [operations](operations.md) for audits, portable backups and restore holds.

## API contract

The running API exposes its full OpenAPI contract at `/docs`. Account-scoped routes require the authenticated session; sensitive routes also require the PIN or a bound confirmation proof.

| Method | Path | Purpose |
| --- | --- | --- |
| GET | `/v1/auth/options` | Public supported verification channels; email preferred |
| POST | `/v1/auth/request-code` | Start register/sign-in/recovery verification with email and locale; contact phone also required at registration |
| POST | `/v1/auth/verify-code` | Complete verification; optionally rotate a recovery code after OTP/PIN sign-in |
| GET | `/v1/auth/me` | Current authorized account/device |
| POST | `/v1/auth/unlock` | Check PIN and reopen the session UI |
| POST | `/v1/auth/logout` | Revoke the current session |
| GET / POST | `/v1/auth/devices`, `/v1/auth/devices/{id}/revoke` | List/revoke device authorization |
| POST | `/v1/auth/confirm-batch` | Create an expiring PIN confirmation for a specific batch |
| GET | `/v1/config`, `/v1/wallet` | Limits, availability, authoritative balance and reservations |
| POST | `/v1/batches` | Reserve a complete batch using `Idempotency-Key` and `X-Confirmation` |
| GET | `/v1/batches/lookup?idempotency_key=…` | Read an uncertain submission without posting again |
| GET | `/v1/batches/{id}`, `/v1/batches` | Read a batch or the latest 50 cached-summary candidates |
| GET | `/v1/history` | Cursor-paginated history with search/status/network filters |
| GET | `/v1/activity` | One ordered cursor timeline combining deposits and recharges |
| POST / GET | `/v1/funding` | Idempotent hosted checkout request / paginated deposits |
| GET | `/v1/funding/lookup`, `/v1/funding/{id}` | Recover a checkout identity and read verification state |
| POST | `/v1/funding/{id}/refresh` | Schedule a fresh provider verification |
| GET | `/v1/payments/return` | Fixed redirect that only schedules verification |
| POST | `/v1/webhooks/flutterwave` | Authenticated durable webhook ingestion |
| POST | `/v1/auth/biometrics/enroll`, `/revoke`, `/challenge`, `/confirm` | PIN-authorized device key management and signed batch confirmation; suffixes share the biometrics prefix |
| POST | `/v1/push/register` | Register an Expo token for the authorized device |
| GET | `/v1/recent-numbers` | Latest four distinct successful numbers, without saved amounts |
| GET | `/v1/recharges/{id}/receipt` | Receipt for a confirmed successful item |
| GET / POST | `/v1/preferences` | Persistent low-balance threshold and notification preference |
| GET / POST | `/v1/notifications`, `/v1/notifications/read` | Cursor-paginated inbox and mark-all-read |

History is ordered by timestamp plus ID. New arrivals do not shift an existing cursor. Search terms, status, and network must match the same recipient. Full transaction references can be searched exactly; short names do not accidentally match a UUID fragment. Search treats `%` and `_` literally. Server history can be paged beyond the latest 50 batches held in the wallet snapshot.

Current app limits are ₦50–₦50,000 per recipient and 50 recipients per batch; verify them against approved provider products before live use. Enabled networks come from configured biller/item mappings. Networks are selected explicitly because prefixes cannot identify ported numbers reliably.

Domain errors use `{ "error": { "code", "message", "details" }, "request_id" }`. Monetary fields reject coercion. Responses include `X-Request-ID` and no-store/security headers.

## Recovery, privacy, and offline viewing

`src/submission.ts` persists a copy of the reviewed recipients and generated idempotency key before dispatch. If storage fails, it does not post. If a result is lost or ambiguous, new batches pause and the identity remains. Reopening, reconnecting, and periodic refresh perform GET lookups only. A lookup 404 does not prove that an earlier request failed; explicit retry uses the original key/payload and a fresh PIN confirmation.

Known results or specific confirmed validation/affordability failures clear the journal. If clearing fails, the identity continues to block a new submission. The API client times out after twelve seconds; a timeout does not establish a failed recharge. Active refresh runs every twenty seconds and on foreground/reconnection.

`protectedStorage.ts` encrypts snapshots and journals with AES-GCM and binds the storage key as authenticated additional data. Native keys live in SecureStore. Browser keys are non-extractable Web Crypto keys in IndexedDB. Account, device, and API namespaces separate wallet data, and snapshots expire after 24 hours. PINs are not persisted. Caches never authorize spending.

A remembered profile can identify the offline lock screen, but reopening still requires online PIN verification. Offline viewing works in an already authenticated foreground session. Snapshots contain up to 50 batches and the separate encrypted timeline cache retains up to 200 entries for 24 hours. History loads older pages online. Cache writes follow successful unfiltered reads so an initial empty render cannot replace saved history.

Funding stores its amount/email/idempotency key in encrypted storage before the first POST. Reopening only looks up the saved identity; explicit retry uses the same request. Once an intent is known to the server, a user may start another payment while the older one remains in deposit history for verification and can reopen its checkout. Unknown requests retain their original identity. Background checks preserve expanded pages and update the current deposit; pull-to-refresh restarts the list. Checkout opens only on the allowed HTTPS Flutterwave host.

Balances hide on app-state changes and browser blur. Inactivity hides the workspace, editor, and receipt sheet behind the lock screen while retaining recipient drafts in memory; returning from a native contact picker can therefore require unlocking without losing the draft. Hidden workspace controls are removed from layout and browser keyboard focus. PIN fields clear on inactivity. Sign-out clears the account snapshot and remembered session; an encrypted unresolved submission journal remains scoped to its account so it can be checked after signing back in.

## Notifications and language

Final-batch notifications are inserted once after all recipients are final. Low-balance notifications trigger on a crossing, then rearm after available balance recovers. Saving a threshold while already below it does not produce a retroactive alert. Notifications omit recipient names, numbers, and balances from their stored message payload.

When enabled, notification creation also queues device deliveries transactionally. The worker checks account/device authorization and preferences, sends privacy-safe Expo payloads, tracks tickets/receipts, retries and revokes dead tokens. Native registration requests permission explicitly; existing permission permits renewal after sign-in/unlock and token changes. EAS/FCM credentials and real device delivery remain external acceptance work. Transport retries may deliver a notification more than once; financial effects remain idempotent.

Typed catalogs in `src/locales/en-NG.ts` and `fr-NG.ts` cover interface, domain and server-error copy. `strings.ts` exposes the selected catalog, and the language choice persists. Amount input, dates, NGN output, statuses and receipts follow the locale. Contract tests check matching catalog keys and French decimal precision.

## Verification and limits

Backend tests cover account security, failed-registration rollback, device/recovery flows, PIN-confirmation binding/expiry, concurrent spending, immutable outcomes, account ownership, paginated history, alerts, migration races, monitoring, and consistent backup/restore. Client tests cover exact currency parsing, normalized duplicates, history filters, receipts, durable-before-dispatch behavior, repeated taps, uncertain lookups, explicit retries, authorization failure, and storage failures.

Playwright runs the exported web app against a fresh database on port 18081. It checks the reference screens with Axe WCAG A/AA analysis, PIN confirmation, mixed outcomes, receipts/clipboard, preferences/inbox, encrypted storage, offline behavior, narrow layouts, locking/draft preservation and recovery-code replacement. Additional scenarios cover checkout response loss, stable request identity, preserved deposit pages, allowed hosted checkout navigation and persisted French preferences. Provider-facing UI responses are controlled in that browser case; separate SQLite/PostgreSQL API contracts exercise actual deposit verification and accounting. `npm run preview:ui` composes the screenshot sheet used in the README.

The CI workflow performs Python lint/format/tests, TypeScript/client tests, Expo compatibility checks, exports, and browser checks. Backend CI and the native Render build install the tested versions in `backend/requirements.lock`. Hosted workflow results still need checking for the revision being deployed. Android JS/assets export does not establish that an APK works on a device; see [Android release](android-release.md).

## Dependency audit, 3 November 2026

The last recorded npm audit reported 11 moderate findings in Expo build tooling, originating from [glob cancellation/traversal](https://github.com/advisories/GHSA-3g3m-2fjr-6pw4) and [minimatch amplification](https://github.com/advisories/GHSA-g3hv-75wg-m249). No high or critical findings were reported. The suggested automatic fix changes Expo major versions. Recheck the lockfile audit and a compatible upstream update before release; the matching `expo-system-ui` package has since been added for native prebuild. The app exposes no user-controlled glob-processing endpoint.

[Implementation status](implementation-status.md) separates implemented code and verification from remaining merchant, infrastructure and Android release acceptance.
