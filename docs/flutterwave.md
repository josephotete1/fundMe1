# Flutterwave integration

The implemented adapter uses **Flutterwave v3** for NGN hosted checkout and Nigerian airtime. Flutterwave is configurable; it is not enabled merely by starting the local app. Contract tests use controlled provider responses. Merchant sandbox acceptance, real delivery, settlement, and live transactions remain unverified.

The supplied live key was checked on 3 November 2026: `GET /v3/banks/NG` returned HTTP 200, while `GET /v3/balances/NGN` returned HTTP 500 “Service error”. This confirms a successful read-only request using the key, not payment or Bills readiness. Keys are preserved in ignored `backend/.env`; their values were removed from `backend/.env.example`. The secret uses `FUNDME_FLUTTERWAVE_SECRET_KEY`. Hosted checkout does not require putting the public key in the app.

The supplied merchant account ID is now saved in the same private file. The [Render Blueprint](render.md) enables hosted wallet funding using these values supplied through Render's secret configuration. The remaining external setup includes deployment, [email verification credentials and a verified sender](email.md), and the merchant webhook address/secret. Termii is disabled. Funding code and its deposit verification tests are already implemented; no live deposit has been executed.

## What is implemented

| Operation | Provider contract | Accounting rule |
| --- | --- | --- |
| Create checkout | `POST /v3/payments`, stable `tx_ref`, fixed return URL | Creates a funding intent and durable jobs; no wallet credit |
| Verify payment | `GET /v3/transactions/{id}/verify` or `verify_by_reference` | Requires successful status, exact amount, NGN, reference, transaction ID, matching mode, and configured merchant ID |
| Purchase airtime | `POST /v3/billers/{biller_code}/items/{item_code}/payment` | Reserve the whole batch first; persist the dispatch marker before sending |
| Verify airtime | `GET /v3/bills/{reference}?verbose=1` | Only an explicit final delivery status with matching reference, number, amount, country and product may capture/release a hold |
| Recover a lost response | `GET /v3/bills/history` filtered by our reference | Search Successful, Failed and Reversed results, including pagination, then request verbose proof |
| Webhook | `POST /v1/webhooks/flutterwave` | Authenticate, commit a sanitized inbox entry and job, acknowledge; verify separately before financial changes |

A request-level `status: success` is not evidence of delivered airtime. No automatic repeat purchase is sent after an ambiguous response or process crash. Reservations remain active while reconciliation is uncertain. History lookups are bounded by time and ten pages per status; oversized or inconsistent results require review. Reversals and disputes are raised for operators, not converted into automatic wallet refunds.

Every verified credit stores immutable evidence and creates balanced postings atomically. Repeated webhook deliveries, callbacks, and funding requests cannot credit the same transaction twice. Overpayments, wrong references and mismatched evidence go to review. The application does not yet provide dedicated virtual bank accounts, customer withdrawals, an automated chargeback/refund workflow, or complete provider settlement/fee accounting.

## Configure real wallet funding

Use [the live configuration template](../backend/.env.example) and [local startup](../README.md#run-with-real-funding), or the [Render Free guide](render.md). Both use PostgreSQL, production mode, live Flutterwave credentials and actual email delivery. The live launcher starts the API and worker together.

1. Save the live key and merchant account ID privately. Keep `FUNDME_PAYMENT_PROVIDER=flutterwave`, `FUNDME_PROVIDER_MODE=live` and `FUNDME_DEMO_ENABLED=false`.
2. Configure the PostgreSQL owner URL, verification email delivery and independent application secrets. New live accounts start at zero. [Email settings](email.md)
3. Set the public HTTPS app address. Register `https://YOUR_APP_HOST/v1/webhooks/flutterwave` and the configured webhook secret in the merchant dashboard.
4. Run `venv/bin/python -m fundme.live check`, build the web app, then run `venv/bin/python -m fundme.live start`. On Render, the Blueprint handles build and startup.
5. Register with your actual email, open Wallet, and complete hosted checkout. The worker verifies the payment before crediting the wallet. `/health/ready` checks worker availability.

Automated tests use an isolated fixture application in `backend/tests`; its sample credits and outcome endpoints are absent from the installed API. Existing local wallets cannot be converted into real funds.

## Webhook authentication

The v3 documentation specifies **`verif-hash`**, compared to the configured secret in constant time. This authenticates the sender's shared secret; it is not a body signature. The default is `FUNDME_FLUTTERWAVE_WEBHOOK_MODE=verif_hash`.

Flutterwave's v4 documentation specifies a base64 HMAC-SHA256 of the raw request body in **`flutterwave-signature`**. That verifier is implemented as `hmac_sha256` for a feed configured to use it. The server never falls back between schemes. Selecting HMAC does not turn the v3 payment/Bills adapter into a v4 API adapter; confirm the actual merchant feed contract before changing the setting.

Webhooks are limited to 64 KiB. Only routing fields and a body hash are persisted; card/bank/customer objects are discarded. Payment-return query parameters only schedule verification and cannot choose a redirect host or credit a wallet.

## Enable airtime

Complete merchant KYC and Bills activation, confirm the permitted server IPs, and fund the provider source balance. Obtain the actual biller and item codes for each supported network from Flutterwave's catalog. Do not copy fixture codes from tests.

Set `FUNDME_AIRTIME_PROVIDER=flutterwave` and populate `FUNDME_FLUTTERWAVE_AIRTIME_BILLERS` with a JSON object:

```json
{
  "MTN": {"biller_code": "YOUR_APPROVED_CODE", "item_code": "YOUR_APPROVED_ITEM"}
}
```

Add AIRTEL, GLO and 9MOBILE only when their mappings are verified. The app exposes configured networks. Current app limits are ₦50–₦50,000 per recipient and 50 recipients per batch; confirm these against merchant/product limits before release. Networks remain an explicit selection because phone prefixes cannot identify ported numbers reliably.

## Acceptance before live use

Exercise a successful deposit, duplicate/late webhook, cancelled checkout, wrong amount/reference/currency, a lost client response, and worker restart. Verify the server's ledger against the provider transaction IDs. Then test each approved airtime network for success, explicit failure, timeout and delayed outcome. Confirm that every successful delivery has one debit and uncertain outcomes retain their holds.

Record provider fees, settlement timing, reversal/dispute behavior, operational limits, and support escalation. The dashboard must confirm the merchant account ID used by `FUNDME_FLUTTERWAVE_ACCOUNT_ID`. No fee estimates or merchant approvals are assumed in this repository.

For live deployment, use a separate PostgreSQL database, `FUNDME_ENVIRONMENT=production`, `FUNDME_PROVIDER_MODE=live`, live credentials, and the [production environment template](../deploy/api.env.example). Enabling live provider processing in a development/test environment is rejected. Configure TLS, backups, alerts and release signing as described in [operations](operations.md) and [Android release](android-release.md). Test and live wallet modes are immutable.

## Official contracts consulted

Reviewed 3 November 2026:

- [Flutterwave Standard](https://developer.flutterwave.com/docs/flutterwave-standard-1)
- [Transaction verification](https://developer.flutterwave.com/docs/transaction-verification)
- [Bill payments and merchant prerequisites](https://developer.flutterwave.com/docs/bill-payment)
- [Create a bill payment](https://developer.flutterwave.com/reference/create-a-bill-payment)
- [Verbose bill status](https://developer.flutterwave.com/reference/get-status-of-a-bill-payment)
- [Bill payment history and status filters](https://developer.flutterwave.com/reference/get-bill-payments-history)
- [v3 webhooks](https://developer.flutterwave.com/docs/webhooks)
- [v4 webhooks](https://developer.flutterwave.com/v4.0.0/docs/webhooks)
