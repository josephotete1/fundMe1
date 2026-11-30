# Deploy fundMe on Render Free — no Docker

The root [render.yaml](../render.yaml) creates **one free native Python web service**. It serves the browser app and API and runs the durable payment worker in a second process on the same service. You deploy from your own Render dashboard; no Render API key, local Docker, sudo, or computer administrator privileges are needed.

Render builds a commit from GitHub. Commit the version you intend to deploy and push it to `origin/release/live-wallet-funding` before selecting the Blueprint. Check the commit shown on Render against `git rev-parse --short HEAD`. The private `backend/.env` file stays on your computer. Enter the five values below in Render's dashboard.

## 1. Create the persistent database

Create a **Free** project at [Neon](https://console.neon.tech/), preferably in Frankfurt near the Render service. Use a new database dedicated to fundMe; the default `neondb` database and `neondb_owner` role work.

In Neon's **Connect** dialog:

1. Select the database owner role and database.
2. Turn **Connection pooling off**. Use the direct hostname, without `-pooler`.
3. Copy the PostgreSQL connection string privately.
4. Change `sslmode=require` to `sslmode=verify-full`. Keep `channel_binding=require` if supplied.

Example shape only:

```text
postgresql://neondb_owner:PASSWORD@ep-YOUR-ENDPOINT.eu-central-1.aws.neon.tech/neondb?sslmode=verify-full&channel_binding=require
```

Do not create a `fundme_runtime` role in the Neon dashboard. The app creates a restricted role through SQL automatically. Dashboard-created Neon roles have extra privileges that the app intentionally rejects. The launcher adds `sslrootcert=system` so TLS uses the host's trusted certificate authorities. Neon requires an unhashed password for role provisioning; it is sent over verified TLS. Other PostgreSQL hosts receive a SCRAM verifier.

**Do not use Render's free PostgreSQL for permanent wallet records:** it expires after 30 days and can subsequently be deleted. Neon Free has usage limits; it does not use that 30-day database expiration. No wallet records or jobs are stored on Render's temporary filesystem.

## 2. Prepare email and payment settings

Create a [Resend](https://resend.com/) API key with sending access. For personal use without a domain, use `onboarding@resend.dev` as the sender and register in fundMe with **the same email address as your Resend account**. Resend restricts its default sender to that recipient. To send verification codes to other people, verify a sending domain and use an address on it. See [email setup](email.md).

For this Free deployment, leave `FUNDME_SMTP_PASSWORD` and `FUNDME_PUBLIC_API_URL` unset. Render blocks outbound SMTP on the ports used by Gmail, so the Blueprint sends codes through Resend over HTTPS. Render provides `RENDER_EXTERNAL_URL` automatically. The launcher uses it for the public API and checkout return address. A local ngrok address would send customers back to your computer. [Render Free service limits](https://render.com/docs/free) · [Render environment variables](https://render.com/docs/environment-variables)

Use your Flutterwave live secret key and matching merchant account ID. Rotate any live credentials that have been shared in chat, including the database owner password, before copying the replacements into Render.

## 3. Deploy the Blueprint

1. In Render, choose **New → Blueprint** and connect `benjaminagogo1/fundMe`.
2. Choose branch **`release/live-wallet-funding`** and Blueprint path **`render.yaml`**.
3. Confirm the preview contains one **Free** Python web service and no paid worker or database.
4. Fill in the five prompted values:

| Setting | Value |
| --- | --- |
| `FUNDME_DATABASE_OWNER_URL` | Direct Neon connection string from step 1 |
| `FUNDME_RESEND_API_KEY` | Private Resend sending key |
| `FUNDME_EMAIL_FROM` | `onboarding@resend.dev` for your own Resend email, or your verified sender |
| `FUNDME_FLUTTERWAVE_SECRET_KEY` | Current Flutterwave **live** secret key from the merchant dashboard |
| `FUNDME_FLUTTERWAVE_ACCOUNT_ID` | Merchant account ID for the same live account |

5. Deploy. The Blueprint generates four independent secrets and selects live funding, production security, and zero-balance new wallets. SMS, airtime dispatch, and push are off until separately configured.

The native build installs the Python package, runs `npm ci`, and exports the web app. It ignores local Expo environment files and uses the hosted page's own origin for API calls. On startup, the app migrates the database and checks its financial integrity, then replaces the migration process with an API/worker supervisor that has no database-owner credentials. A process failure stops both children so Render can restart the service. Restarting preserves wallet records, queued work, and any restore hold.

Watch Render's logs for `Migrations, runtime permissions and financial integrity verified`, followed by the Uvicorn startup message. Open your `https://...onrender.com` address. `/health/database` should return `{"status":"ready"}`; `/health/ready` should do the same after the worker's first heartbeat.

### Manual web-service setup

If you prefer **New → Web Service**, use these exact settings:

| Render field | Value |
| --- | --- |
| Branch | `release/live-wallet-funding` |
| Language | Python 3 |
| Root directory | Leave blank |
| Instance type | Free |
| Build command | `bash deploy/render-build.sh` |
| Start command | `python -m fundme.hosting start` |
| Health check path | `/health/database` |

Copy settings from [deploy/render.env.example](../deploy/render.env.example) into Render's **Environment** page and fill the blank values. Generate a separate long random value for each of the four application/runtime secrets; preserve them between deploys. The Blueprint does this automatically. Do not enter the private values into GitHub or the mobile app. No pre-deploy command or Render shell is required.

## 4. Enable the Flutterwave webhook and fund your wallet

In the Flutterwave dashboard, enable the payment webhook and configure:

| Setting | Value |
| --- | --- |
| Webhook URL | `https://YOUR-APP.onrender.com/v1/webhooks/flutterwave` |
| Secret hash | Copy `FUNDME_FLUTTERWAVE_WEBHOOK_SECRET` from Render's environment |
| Authentication | v3 `verif-hash` |
| Failed webhook retries | Enable the provider's retry option |

The app supplies the checkout return URL automatically. Returning from checkout or receiving a webhook only schedules verification; neither can credit the wallet directly. The worker verifies the payment, merchant, amount, currency and reference before crediting it once.

Open the hosted app, register with your email, enter the delivered code, choose a PIN and save your recovery code. Your new wallet starts at **₦0**. Choose **Wallet → Fund Wallet**, enter an amount and confirm your email, then open Flutterwave checkout. After paying, return and use **Check payment status** if needed. Complete the [provider acceptance checks](flutterwave.md#acceptance-before-live-use) before relying on the installation for real funds.

Local test wallets remain local and cannot be converted into live wallets. Dedicated bank-account funding and customer withdrawals are not implemented. Airtime is a separate activation: once Bills access and real network mappings are verified, set `FUNDME_AIRTIME_PROVIDER=flutterwave` and `FUNDME_FLUTTERWAVE_AIRTIME_BILLERS` in this service's environment and redeploy.

## Free-tier behavior and limits

Render Free sleeps after 15 minutes without inbound traffic and takes about a minute to wake. The API and worker both stop while asleep. Wallets and pending jobs remain in PostgreSQL; the next app visit or webhook wakes the service and reconciliation resumes. If a webhook times out during startup, provider retries and the already-persisted verification job provide recovery. Do not pay again solely because the app is waking or a deposit is pending.

This is a personal-use setup with delayed processing, not an always-on financial service. Render's free instance hours, build minutes, and bandwidth and Neon's compute/storage quotas still apply. Current Neon Free compute is 100 CU-hours per project/month; the worker keeps the database active while the web service is awake. A continuously active app can exceed that quota. Do not use artificial keepalive requests to defeat platform sleep. Provider payment fees remain applicable; a free host does not make transactions free.

Render's documented free-tier restrictions include no persistent disks or interactive shell. Database initialization therefore runs in the startup command, never against local SQLite. Use the Neon dashboard and [operations guide](operations.md) for backups/restores; retain an off-host export and verify recovery before relying on real balances. The Blueprint does not provision scheduled backups or alert routing.

## Troubleshooting and later updates

| Symptom | Check |
| --- | --- |
| Startup configuration error | All five private values are filled; no surrounding quotes in Render values; owner URL uses a direct hostname and `sslmode=verify-full` |
| Runtime-role privilege error | Let the app create the runtime role through SQL. If a privileged role with that name already exists, select a new name such as `fundme_runtime_app` |
| Email delivery fails | Correct Resend key; own Resend account email for `onboarding@resend.dev`, otherwise verified sender/domain |
| First page or API request is slow | Allow the free service to wake, then retry |
| Checkout is preparing or payment pending | Check `/health/ready`, worker logs, Flutterwave credentials and webhook retries; do not create another payment to recover an uncertain one |
| App displays test funds | You opened the local installation. Register on the new hosted address |
| Airtime unavailable | Funding and airtime have separate provider settings; Bills access and approved mappings are required |

Automatic deployments are off. Deploy the latest tested commit manually when ready. The startup migration runs on each deploy/wake and is idempotent. Use one fundMe installation per database, preserve generated secrets, and take a backup before schema changes. To switch branches, update the service's `branch` field and Blueprint source together.

For a custom domain, configure it in Render and set `FUNDME_HOSTED_ORIGIN=https://YOUR-DOMAIN`; redeploy and update the Flutterwave webhook URL. Native Android builds require that HTTPS address as `EXPO_PUBLIC_API_URL`. Client-IP proxy trust remains explicit: without verified `FUNDME_TRUSTED_PROXY_IPS`, some users can share the proxy's conservative IP request limit. Never set the proxy allowlist to `*`.

Requirements checked 4 November 2026: [Render Free](https://render.com/docs/free), [native runtimes](https://render.com/docs/native-runtimes), [Blueprint schema](https://render.com/schema/render.yaml.json), [Neon Free quotas](https://neon.com/docs/introduction/plans), [Neon roles](https://neon.com/docs/manage/roles), [Resend default sender](https://resend.com/docs/knowledge-base/403-error-resend-dev-domain).
