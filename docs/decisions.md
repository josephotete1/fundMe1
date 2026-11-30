
---

Current implementation is recorded in section 22 and [implementation status](implementation-status.md). Earlier sections preserve the original decision history.

## 15. Updated Technology Direction: Mobile Application and Backend

**Status:** Technology direction updated; final framework selection remains subject to confirmation.

### 15.1 Backend Language

The current backend language direction is **Python**, replacing the earlier Go recommendation.

FastAPI is a candidate framework for implementing the backend API, but the framework choice should be confirmed before implementation.

The backend must be responsible for:
- Account authentication and device authorization.
- Server-authoritative wallet balances and transaction records.
- Deposit verification and wallet crediting.
- Atomic reservation of funds before batch recharge processing.
- Airtime-provider integration and transaction-status verification.
- Idempotency and duplicate-request prevention.
- Refunds/releases after confirmed failures.
- Transaction reconciliation, audit records, and security controls.

The backend language or framework must not weaken the financial safety requirements established in this document.

### 15.2 Mobile Framework Options

Two approaches have been considered for the Android application.

**Option A: React Native + TypeScript**

Build the mobile application using React Native for the user interface and TypeScript for application code.

Potential advantages:
- TypeScript provides static type checking for many programming errors.
- React Native supports native Android user-interface components.
- Shared application code may be reusable if iOS support is introduced later.
- The approach may be attractive when developing with JavaScript and TypeScript is a priority.

Potential challenges:
- Some Android capabilities depend on third-party libraries or native modules.
- Biometric authentication, secure credential storage, phone contacts, notifications, and local persistence require compatible implementations.
- Dependency upgrades can introduce compatibility problems.
- Troubleshooting some issues may require knowledge of both TypeScript and native Android development.
- Cross-platform capability does not remove the need to test on real Android devices.

**Option B: Kotlin + Jetpack Compose**

Build a native Android application using Kotlin and Jetpack Compose.

Potential advantages:
- Direct access to Android platform APIs and development tools.
- Native support for Android-specific application lifecycle and platform integration.
- Fewer cross-platform abstraction layers when implementing Android-specific capabilities.
- A natural fit when Android is the only supported platform for the foreseeable future.

Potential challenges:
- Kotlin and Android development concepts must be learned if they are not already familiar.
- Supporting iOS later would generally require a separate native implementation or an additional cross-platform strategy.

### 15.3 Current Position

React Native + TypeScript is a viable candidate for fundMe. Kotlin + Jetpack Compose remains an alternative, not a finalized requirement.

The decision should consider:
1. The developer's current skills and learning direction.
2. Reliability of the required security and device-integration libraries.
3. Development and long-term maintenance effort.
4. Testing and debugging complexity.
5. The possibility of supporting iOS in the future.

**Do not select a framework solely because it is popular or because it promises faster development.** The chosen stack must support the complete set of fundMe requirements.

---

## 16. Mobile Application and Backend Responsibilities

Regardless of the mobile framework selected, the application should maintain a strict boundary between the mobile client and the backend.

### 16.1 Mobile Client Responsibilities

The mobile application is responsible for:
- Displaying the wallet balance and transaction history returned by the backend.
- Allowing users to select recipients and enter airtime amounts.
- Calculating and displaying the proposed batch total before confirmation.
- Warning about insufficient funds as soon as the proposed total exceeds the available balance.
- Presenting the final batch review and requesting biometric or six-digit PIN confirmation.
- Displaying deposit, recharge, and batch statuses returned by the backend.
- Providing receipts, batch summaries, and the Android share interface.
- Managing permitted local caching and clear offline indicators.
- Requesting phone-contact permission only when the user selects the phonebook option.

Client-side validation should improve usability, but it must never replace backend validation.

### 16.2 Backend Responsibilities

The backend is the authoritative source for financial and transaction decisions.

It must:
- Verify the user's identity and authorization.
- Calculate the authoritative available wallet balance.
- Atomically reserve funds for a complete batch before starting any recharge.
- Reject an unaffordable batch without starting partial recharges.
- Verify deposits through trusted payment-provider mechanisms.
- Verify airtime outcomes through provider status checks and authenticated webhooks where available.
- Ensure repeated requests cannot credit or debit the wallet more than once.
- Preserve pending reservations until uncertain outcomes are resolved.
- Release or refund funds only after a failure is confirmed.
- Maintain auditable transaction and ledger records.
- Reconcile unresolved transactions with provider records.

The mobile application must never determine a successful deposit or recharge merely because a request was submitted or a client-side callback was received.

### 16.3 Logical Architecture

The following is the recommended logical separation, independent of the final mobile framework.

```text
fundMe Android Application
(React Native + TypeScript OR Kotlin + Jetpack Compose)
                    |
                    | HTTPS API
                    v
             Python Backend
          (FastAPI is a candidate)
                    |
          +---------+---------+
          |         |         |
          v         v         v
      Database   Payment    Airtime
                 Provider   Provider
```

Provider credentials must remain on the backend or in an appropriate secrets-management system. The mobile application must not contain private provider API keys.

---

## 17. React Native + TypeScript: Specific Risks and Recommendations

If React Native + TypeScript is selected, the following considerations should guide implementation.

### 17.1 Native Android Integration

Before building the complete application, verify that maintained libraries or suitable native implementations are available for:
- Biometric authentication.
- Secure storage of device credentials.
- Phone-contact access and permission handling.
- Local transaction-history caching.
- Android notifications.
- Sharing receipts and batch summaries.
- Required application lifecycle and network-state behavior.

Check compatibility with the chosen React Native version, Android versions, and other dependencies.

If a critical capability requires custom Kotlin code, isolate it behind a clear interface rather than scattering native-specific logic throughout the TypeScript application.

### 17.2 Transaction State Management

The interface must distinguish between:
- Pending transactions.
- Transactions currently processing, where supported.
- Confirmed successful transactions.
- Confirmed failed transactions.
- Unresolved outcomes requiring further verification.

A network timeout is not proof that a transaction failed.

After the app reopens or connectivity returns, the application should retrieve the existing transaction's latest status from the backend. It must not automatically submit the original recharge batch again.

### 17.3 Library and Dependency Management

- Prefer actively maintained libraries with documented Android support.
- Review release history, known security issues, and compatibility before adoption.
- Pin or control dependency versions and test upgrades before releasing them.
- Avoid adding packages without a clear requirement.
- Document any custom native module and its purpose.
- Test important integrations on real Android devices, not only emulators.

### 17.4 Security Boundary

Biometric and PIN prompts in the mobile application are part of the user-authentication experience. They do not replace server-side authorization.

The backend must independently validate the user's session, device authorization, and permission to perform the requested operation. Sensitive credentials must be handled using appropriate secure mechanisms.

A six-digit PIN must not be stored as plaintext, and sensitive operations must be protected against brute-force attempts and unauthorized replay.

---

## 18. Recommended Technology Decision Process

Before finalizing the mobile framework, build a small technical prototype that tests the most important integration points rather than building the entire application first.

### Prototype objectives

1. Open the Android application and authenticate using biometrics, with the required PIN fallback.
2. Store and retrieve necessary credentials using an appropriate secure-storage mechanism.
3. Request phone-contact permission only when the user chooses to select a contact.
4. Call a development backend over HTTPS.
5. Display a simulated deposit or recharge status returned by the backend.
6. Handle loss of connectivity and refresh transaction status when connectivity returns.
7. Generate and share a sample receipt through Android's share interface.

Use simulated financial operations for this prototype. Do not move real money or issue real airtime until the backend's accounting and provider-verification flows have been implemented and tested.

Evaluate the effort, reliability, library compatibility, and debugging experience. The prototype should inform the framework decision, not become a substitute for the full production design.

---

## 19. Updated Technical Decision Log

| Decision or proposal | Current status |
|---|---|
| Backend language | Python is the current direction. |
| Backend framework | FastAPI is a candidate; final selection remains open. |
| Mobile framework | React Native + TypeScript is under consideration. |
| Native Android alternative | Kotlin + Jetpack Compose remains a viable alternative. |
| Database | PostgreSQL remains a proposed option; final selection remains open. |
| Hosting and deployment | Not finalized. |
| Payment provider | Not finalized. |
| Airtime provider | Not finalized. |
| First funding method to implement | To be selected after provider and safety evaluation. |
| iOS support | Not part of the first-release commitment; future support may influence the framework decision. |

### Change-control note

This section updates the earlier proposed Go backend direction to Python and records the mobile-framework comparison.

The confirmed product requirements in the preceding sections remain in force. Technology proposals must not be interpreted as permission to change wallet accounting, transaction verification, batch reservation, security, or other confirmed product behavior.

---

## 20. Local Prototype Implementation — 3 November 2026

**Status:** Implementation choices for evaluation; production decisions remain open.

The local prototype uses **Expo 58, React Native, and TypeScript** for Android and a web preview, **Python/FastAPI** for the API, and **SQLite** for a durable sample wallet. This records the implementation already started; it does not finalize the release architecture or provider choices.

The prototype exercises full-batch reservation, per-recipient simulated outcomes, duplicate prevention, receipts, recent numbers, offline viewing, and safe recovery of interrupted submissions. Backend financial invariants and client recovery paths have automated tests. Native contacts use Expo’s current `Contact.presentPicker()` API; only read access is requested when selecting a contact.

All money and airtime are simulated. Account authentication, device protection, biometric/PIN confirmation, deposits, and provider verification are still release requirements and have not been replaced with demo behavior.

See [development notes](development.md) for the API, persistence model, testing instructions, dependency audit, and remaining work. Use the prototype to evaluate the mobile/backend approach before confirming the production stack.

---

## 21. Reference UI and Account Implementation — 3 November 2026

**Status:** Implemented in the workspace; production release remains pending.

The current implementation follows the eight-screen design supplied in `fundme.png`, including its emerald palette, wallet/phone illustrations, welcome and sign-in layout, home actions, recipient selection, review, processing, success, and history. Inter fonts and scalable vector artwork keep these screens consistent across screen sizes. Application-wide “demo” branding is removed; simulated wallet balances and receipts retain factual test-fund disclosures.

This update supersedes section 20’s earlier account status. Phone-code registration and sign-in, server PIN checks, one active device, explicit replacement/revocation, recovery codes, and rate limits now work through the authenticated API. Registration and wallet creation are atomic. A replacement recovery code requires OTP plus the existing PIN. Batch PIN confirmations bind to the exact request and are consumed with the reservation transaction. Native biometric signing and server verification remain open.

SQLite now has transactional account/activity migrations, account-owned wallets, paginated history, preferences, and an in-app notification inbox. The client has encrypted account/device-specific cache and submission storage. Consistent backup/restore, local ledger verification, readiness, and protected metrics are implemented. HTTPS/service and Android build/release templates are prepared for review.

These changes do not finalize a payment/airtime provider or convert the ledger into a production financial service. Verified deposits, provider webhooks, durable dispatch/reconciliation, PostgreSQL, native biometrics, phone push, signed packages, and release acceptance are recorded as remaining work in [implementation status](implementation-status.md). No live payment, airtime, SMS, deployment, or store release has been performed.

---

## 22. Financial and Native Integration — 3 November 2026

**Status:** Integration code implemented; live merchant and Android release acceptance pending.

Following the request to proceed with implementation and the possible use of Flutterwave, the backend now includes a configurable Flutterwave v3 checkout/Bills adapter, server-verified deposits, explicit webhook authentication, a durable outbox/worker, and status/history reconciliation. No possibly accepted airtime purchase is automatically resent. Reversal/dispute and mismatched evidence paths require review.

PostgreSQL migrations and immutable balanced postings are implemented alongside SQLite development storage. Local sample, provider test and live wallet modes are separated permanently. Portable backups preserve provider evidence and restore into an empty store with a spending hold; restored dispatches remain verification-only. Production configuration now supports PostgreSQL, HTTPS, private secrets and separate API/worker services rather than rejecting production unconditionally.

The Android module signs server challenges with a per-use biometric-protected Keystore key. The server verifies its enrolled public key and action binding; hardware attestation is not implemented. Push registration/delivery tracking, combined deposit/recharge pagination, encrypted timeline caching and English/French interface catalogs are also implemented.

Flutterwave remains an integration option, not a claim of merchant eligibility or completed live transactions. No production service, compiled Android package, native device acceptance, or store release has been completed. [Flutterwave setup](flutterwave.md), [operations](operations.md), [Android release](android-release.md), and [implementation status](implementation-status.md) supersede older implementation-status statements above.

