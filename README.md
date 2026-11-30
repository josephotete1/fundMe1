# fundMe

An Android and web app for recharging multiple Nigerian phone numbers in one batch, built with Expo, React Native, TypeScript, Python/FastAPI, and PostgreSQL. PostgreSQL stores live account and payment records.

## Code documentation

Open the source files below to read the comments beside the blocks they explain. The [code walkthrough](docs/code-walkthrough.md) also traces one ₦250.50 deposit across those files.

| To understand | Read |
| --- | --- |
| How the screen handles a tap, saves a request and recovers after a network interruption | [FundingScreen.tsx](mobile/src/screens/FundingScreen.tsx) |
| Which code actually changes the balance | [FundingService.credit in funding.py](backend/src/fundme/funding.py) |
| How Render starts the API and worker | [Hosting startup](backend/src/fundme/hosting.py) and [Render Blueprint](render.yaml) |

## App overview

The interface implements the eight screens in [fundme.png](fundme.png): welcome, sign-in, home, recipient selection, batch review, processing, success, and history. It also includes email registration/sign-in, hosted wallet funding, English/French interfaces, light/dark appearance, account recovery, device management, receipts, notifications, and server-authorized PIN or Android device-signature confirmation.

The browser adapts to a desktop workspace from 960 pixels: sidebar navigation, a wide dashboard, split sign-in, and side-by-side funding, recipient, confirmation and settings panels. Smaller windows keep the phone layout, and resizing preserves a recharge draft. [Phone screen preview](docs/ui-preview.png).

![fundMe desktop workspace](docs/desktop-preview.png)

The Flutterwave v3 integration is implemented behind explicit configuration. It verifies payments before crediting wallets and uses a durable worker for checkout, airtime, webhooks, reconciliation, and push notifications. No live merchant transaction or production deployment has been performed. See [Flutterwave setup](docs/flutterwave.md) and [implementation status](docs/implementation-status.md).

The normal installation uses real Flutterwave payments. It has no simulated recharge controls or sample opening credit. Existing non-live records are preserved as historical data and cannot be converted into real money. Automated checks use a separate fixture application outside the installed backend package.

## Run with real funding

Use Python 3.12+ and Node 22.18+; Node 24 LTS is recommended. For the simplest hosted setup, follow the [Render Free guide](docs/render.md). No Docker or computer administrator access is required.

For a backend running on your own computer, supply the external PostgreSQL owner URL, verification email settings, Flutterwave live key and merchant ID, public HTTPS app address and application secrets in private `backend/.env`. Your public HTTPS address must forward to the local backend so Flutterwave can reach its callback. The launcher reads this file without executing it as shell code. See the [configuration template](backend/.env.example) and [Gmail SMTP or Resend instructions](docs/email.md).

From the repository root:

```sh
python3 -m venv venv
venv/bin/python -m pip install -r backend/requirements.lock -e 'backend[dev]'
venv/bin/python -m fundme.live check
```

The check lists missing variable names without revealing secrets or contacting payment/email providers. It never falls back to a sample wallet. Once configuration is complete, build the web app:

```sh
cd mobile
npm ci
npm run export:web
cd ..
venv/bin/python -m fundme.live start
```

The app, API and payment worker run together on port 8000. Open the configured **public HTTPS address** for sign-in and checkout. Startup migrates PostgreSQL and switches to restricted database credentials before serving requests. `FUNDME_DEMO_ENABLED=true` is no longer a supported local-app command. The old SQLite wallets are not opened or altered by this launcher.

For a local installation using ngrok, keep the authenticated agent running alongside the backend. To reopen an existing endpoint after a restart, run `venv/bin/ngrok http http://127.0.0.1:8000 --url "$FUNDME_PUBLIC_API_URL" --inspect=false` in another terminal with `FUNDME_PUBLIC_API_URL` set to your assigned HTTPS address. In the Flutterwave dashboard, set the webhook URL to that address followed by `/v1/webhooks/flutterwave`.

Client startup (`npm start` or `npm run web`) clears Metro’s cache so renamed files are rebuilt. You can use `npm run web` for editing client code, but it does not activate a payment backend. Use the combined HTTPS installation above for real deposits. Backend settings are loaded by `fundme.live`; a direct Uvicorn invocation expects environment variables and now defaults to production.

## First use

1. Open the live app and choose **Get Started**. Enter your name, email and Nigerian contact phone number.
2. Read the actual verification email, enter its six-digit code, create a PIN, and save your recovery code. Normal app login no longer uses terminal codes.
3. Your wallet starts at **₦0**. Open **Wallet → Fund Wallet**, enter an amount and confirm your email, then complete Flutterwave checkout.
4. Return to the app. The worker verifies the payment and credits your wallet once; pending payments remain pending until verified.
5. Once Flutterwave Bills access and network mappings are configured, add recharge recipients, review the batch and confirm with your PIN. Status comes from provider verification; there are no buttons for choosing an outcome.
6. View receipts and History. Profile includes device authorization, recovery-code replacement, notifications, language and appearance.

Set the optional `FUNDME_SUPPORT_EMAIL` to your public payment-support mailbox to show customers an email action with their payment reference. Customers can also copy the reference from Wallet.

Reopening a remembered session requires an online PIN check. Email sign-in requires a fresh email code and the existing PIN. Recovery requires a fresh verification code and your saved recovery code. Existing local phone-only test accounts are not live accounts; register on the configured live installation.

## Android

Run `npm start` from `mobile/` for an Expo Go preview. The custom biometric module requires an installed native build. With the Android SDK, JDK 21, and an emulator or phone configured, `npm run android` compiles a development app. For an isolated HTTP test backend, set `FUNDME_NATIVE_TEST=true` and an explicit `EXPO_PUBLIC_API_URL` before compiling; Android emulators reach the host through `10.0.2.2`.

Standalone preview and production builds require an HTTPS backend. [Android release instructions](docs/android-release.md) cover local test APK/AAB builds, EAS profiles, Maestro and Keystore tests, and release checks. Native prebuild and module linking passed; APK/AAB compilation and device tests remain pending Android SDK license approval and a device/emulator.

## Flutterwave and the worker

Follow [Flutterwave setup](docs/flutterwave.md) to supply merchant credentials, callback URLs, and approved airtime biller/item mappings. The live launcher starts the worker automatically. Existing non-live wallets cannot receive live deposits.

Provider readiness requires a recent worker heartbeat. The client never sends provider secrets or authorizes a credit from a checkout redirect. [Operations](docs/operations.md) covers PostgreSQL migrations, reconciliation, backups, restore holds, HTTPS, and service configuration.

## Render hosting

[render.yaml](render.yaml) prepares **one Free native Python service**, serving the web app and API and running the payment worker together. **No Docker, sudo, or Render API key is needed.** Use an external persistent PostgreSQL database such as Neon Free; Render's own free database expires after 30 days. The service sleeps when idle, so pending payments resume verification when it wakes.

[Render deployment instructions](docs/render.md) give the exact dashboard settings and five private values for database access, Resend email and Flutterwave live funding. Startup applies migrations before launching the API/worker with restricted database permissions. The same guide explains free usage limits, webhook retries and a personal email setup without a custom domain. No hosting resources have been created or charged.

## Checks

From the repository root:

```sh
venv/bin/python -m pytest backend/tests
venv/bin/ruff check backend
venv/bin/ruff format --check backend
```

Set `FUNDME_TEST_POSTGRES_URL` to an isolated PostgreSQL test cluster to include integration tests against that engine. The test user must be able to create/drop disposable databases. Without it, PostgreSQL cases are skipped.

From `mobile/`:

```sh
npm run typecheck
npm test
npm run export:web
npm run export:android
npx playwright install chromium
npm run test:e2e
npm run preview:ui
```

Browser tests build a separate bundle and serve the app and API together on isolated port **18081** with a temporary database and the hosted content security policy. Normal development servers on 8000/8081 can stay running. Set `FUNDME_E2E_PYTHON` if Python is outside `venv/`, or `PLAYWRIGHT_CHROMIUM_EXECUTABLE_PATH` to use an installed Chrome. The preview command creates `docs/ui-preview.png` and `docs/desktop-preview.png` from actual browser screenshots.

Exports are written to `mobile/dist/web` and `mobile/dist/android`. The Android export contains JavaScript/assets; it is not an APK or AAB.

## Project references

- [Development, API, account security, caching, and verification](docs/development.md)
- [Email registration and delivery setup](docs/email.md)
- [Current implementation and production dependencies](docs/implementation-status.md)
- [Backup, restore, monitoring, and HTTPS configuration](docs/operations.md)
- [Render deployment and wallet funding activation](docs/render.md)
- [Flutterwave contracts, configuration, and merchant acceptance](docs/flutterwave.md)
- [Android builds and release operations](docs/android-release.md)
- [Product requirements and roadmap](docs/fundMe_Product_Design_Decisions_and_Roadmap.md)
- [Technology decisions](docs/decisions.md)
