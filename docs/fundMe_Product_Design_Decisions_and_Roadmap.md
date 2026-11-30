# fundMe — Product Design Decisions & Development Roadmap

**Document type:** Product requirements, design decisions, and implementation guidance  
**Product:** fundMe  
**Platform:** Android (first release)  
**Status:** Working baseline for co-development  
**Prepared:** 28 October 2026  
**Audience:** Product owner, Android developer, backend developer, QA/testing, and future maintainers

---

## 1. Purpose of this document

This document consolidates the product decisions made for **fundMe** into one shared reference for development. It describes what the first release should do, how it should behave, the safety rules that must be preserved, and a suggested implementation sequence.

It is intended to prevent different developers from making conflicting assumptions. Requirements marked **Confirmed** reflect decisions already made. Technical choices marked **Proposed** are recommendations to evaluate before implementation; they are not presented as decisions the product owner has already approved. Any genuinely unresolved technical or operational choice should be recorded in the decision log rather than silently assumed.

## 2. Product vision and scope

### 2.1 Product vision

fundMe is a personal-first Android application that lets a user fund an in-app wallet and recharge airtime for multiple Nigerian phone numbers in one batch. It is being built to solve a practical personal problem. Friends may find it useful later, but public commercialization is not the current goal.

### 2.2 First-release scope

**In scope**
- Android application.
- Account registration and secure sign-in.
- In-app wallet with verified deposits.
- Airtime recharge for multiple recipients in one batch.
- Nigerian phone numbers only in the first release.
- Per-recipient transaction status, transaction history, receipts, and batch summaries.
- Phonebook selection, manual number entry, and a short recent-number list.
- Offline access to cached, non-sensitive information, with clear warnings.
- Account recovery and single-active-phone protection.
- English interface, light mode by default, optional dark mode.

**Not in the first release**
- Mobile data purchases. Keep the design extensible so data can be added later, but do not show a disabled Data action in the first release.
- International top-ups.
- Loans or credit.
- Loyalty schemes or rewards.
- A separate in-app address book or recipient groups.
- An offline queue that submits recharges later without the user's active confirmation.
- Public monetization or business-first optimization as a product goal.

### 2.3 Product principles

1. **Correctness before convenience:** money and recharge status must be accurate.
2. **Never guess a transaction outcome:** pending is not success or failure.
3. **No duplicate money movement:** protect every money-moving operation against accidental replay.
4. **The server is authoritative:** local balances and client messages cannot authorize financial actions.
5. **Explicit confirmation:** the user reviews all recipients and amounts before a batch is submitted.
6. **Personal-first, not overengineered:** build a dependable first release without premature microservices or infrastructure complexity.
7. **Privacy by default:** show only necessary information, particularly on lock screens and while the wallet balance is hidden.

## 3. Confirmed product decisions

| Area | Confirmed decision |
|---|---|
| Name | **fundMe** is the working app name. |
| Platform | Android first. |
| Wallet model | A separate in-app wallet, funded through a payment service. |
| Funding methods | Support both bank transfer to a dedicated account and payment checkout eventually. Start with whichever method is simpler and safer after evaluating providers and implementation requirements. |
| Deposit amount | User enters any amount permitted by the payment provider; do not restrict funding to preset amounts only. |
| Funding fees | Show any applicable fee separately before payment, including amount to add, fee, and total payable. |
| Deposit confirmation | After verified credit, show a success screen with amount added, any fee, updated wallet balance, transaction reference, and date/time. Pending deposits must not be shown as successful. |
| Add Money entry | Open a screen where the user chooses Bank Transfer or Payment Checkout. |
| Offline opening | App may open offline and show last-known balance with an “Offline — balance may be outdated” warning. Cached history/recent numbers may be viewed. Funding and recharging require internet. |
| Updates | Notify the user when an update is available; let the user choose when to update. |
| Active phone | One active phone per account. Authorizing a replacement phone revokes the previous phone’s access. |
| Home screen | Show wallet balance and a prominent “Recharge Multiple Numbers” action. Do not show recipient lists on the home screen. |
| First-release service action | Show Airtime only. Do not show a disabled Data option. |
| Balance visibility | Hidden by default behind an eye icon. Hide it again whenever the app is reopened, regardless of the previous visibility choice. |
| Language | English initially; structure the app so more languages can be added later. |
| Appearance | Light mode by default; offer an option to switch to dark mode. |
| Recipient sources | (1) phone contacts, (2) the last four successfully recharged numbers, or (3) manual number entry. |
| Separate recipient book | Do not build a separate app-managed address book or recipient groups. Manual entries do not automatically become saved contacts. Transaction records may retain details needed for history and accounting. |
| Contact permission | Ask for phonebook permission only when the user chooses to select a phone contact, not during registration. |
| Recent numbers | Show the last four successfully recharged numbers on the recipient-selection screen when a new batch begins, not on the home screen. |
| Recent-number timing | Add a number to recent numbers only after the airtime provider confirms success. Pending and failed attempts do not qualify. |
| Number duplicates | Warn and prevent the same number from being added twice within one batch. The same number may be recharged again in a later batch. |
| Number matching | Show a phone contact's name when a match is available. If no contact match exists, ask the user to provide a name before batch confirmation. This name is transaction context, not a saved app contact. |
| Network | Detect the network automatically when reliable, while allowing manual correction before confirmation. |
| Amounts | Offer suggested presets (for example ₦100, ₦200, ₦500, ₦1,000) and custom entry. Validate amounts against the selected provider's current rules. Enter each recipient's amount afresh; do not store a permanent default amount for a recipient. |
| Batch review | User can edit numbers, networks, amounts, add recipients, or remove recipients before confirmation. Recalculate the total immediately. |
| Insufficient balance | If the batch total exceeds available funds, block the whole batch. Do not start a partial batch. Warn as soon as an entered amount pushes the total above the available balance; show total, available balance, and shortfall. |
| Batch submission | Confirm the complete batch once. After submission, show the status of each recipient independently as results arrive. |
| Success definition | A recharge is successful only when the airtime provider confirms success—not merely when a request is accepted or submitted. |
| Failure handling | Automatically release/refund the reserved amount only after failure is confirmed. Pending/uncertain outcomes remain reserved until verified. |
| No post-submit cancel | Do not provide a cancel button after a batch has been submitted. Track the outcome and handle confirmed failures safely. |
| App closes mid-batch | On reopening, show the latest available statuses and refresh online. Never resubmit simply because the app was closed or reopened. |
| Authentication | Require biometric authentication or a six-digit PIN when opening the app and again when confirming a recharge batch. |
| Registration | Phone number plus one-time verification code (OTP). |
| Phone-number change | Allow an in-app change after verifying ownership of the new number and completing additional security checks. |
| Forgotten PIN / recovery | Use the registered account plus additional verification before allowing sensitive wallet operations. |
| Lost phone | Allow secure recovery on a replacement phone. Cloud-backed wallet/history should be restored; old-phone access should be revoked; authorize the new phone before sensitive wallet actions. |
| Deposit authorization | Do not add an extra app biometric/PIN step before starting a wallet deposit; the payment provider handles payment authorization. |
| Ledger | Maintain a complete ledger of deposits, airtime deductions, confirmed refunds/releases, fees, and resulting balance after each transaction. |
| Reservations | Reserve funds for a confirmed batch before processing. Successful recharge amounts become deductions; confirmed failures release/refund funds; pending or uncertain items remain reserved. |
| Spending limits | No separate daily spending limit. Available funds after reservations constrain spending. |
| Low-balance alerts | User defines a threshold. Notify only when balance crosses from at/above threshold to below it. Do not repeat while it remains low; notify again only after recovery and a later drop below threshold. |
| Deposit interruption | If connection is lost after a bank debit or during checkout, check provider status automatically when connectivity returns. Credit only after verified payment; do not blindly ask the user to pay again. |
| Offline balance | Display last known balance with an outdated warning. Never use stale local balance to authorize a recharge. Refresh from the server when online. |
| Receipts | Successful recharge receipt includes recipient name if available, phone number, network, amount, date/time, transaction reference, and confirmed status. |
| Sharing | Receipts and batch summaries can be shared through the Android share menu. Sharing must not give another app access to the wallet. |
| Batch summary | Include batch reference, total amount, recipients, each amount, and each status. Shareable through Android share menu. |
| Notifications | Send one phone notification when the entire batch reaches final statuses. Example: “3 successful · 1 failed.” Do not put phone numbers or sensitive wallet details on the lock screen. |
| Pending batches | If any transaction remains pending, wait until all outcomes are resolved before sending the final batch notification. |
| History | Search/filter by recipient, phone number, date, network, amount, and status. |
| Batch retry safety | Reopening the app must not replay the batch. Retry logic must distinguish safe status checks from potentially duplicate purchase requests. |

## 4. Core user journeys

### 4.1 Register and secure the app
1. User enters a phone number.
2. Verify ownership using a one-time verification code.
3. Establish account credentials/security state.
4. Offer biometric authentication where available, with a six-digit PIN alternative/fallback.
5. Protect app opening and batch confirmation with biometric or PIN.
6. Do not request phonebook access during registration.

**Implementation note:** Exact fallback and recovery flows should be specified and tested before release. Never store a raw PIN. Use a suitable server-side or device-secure verification design and rate-limit attempts.

### 4.2 Fund the wallet
1. User taps **Add Money**.
2. Show **Bank Transfer** and **Payment Checkout**.
3. User chooses a method and enters an amount permitted by provider rules.
4. Show amount to add, applicable fee, and total payable before the user commits.
5. Start payment through the chosen provider.
6. Verify payment status with the backend/provider using a trusted server-side mechanism.
7. Credit the wallet exactly once after verification.
8. Show a deposit success screen with the amount, fee (if applicable), updated balance, reference, and date/time.
9. If status is pending or connectivity is interrupted, show a pending state and reconcile automatically when online. Never credit from an unverified client callback or instruct the user to pay again without checking the existing transaction.

### 4.3 Create and submit an airtime batch
1. User taps **Recharge Multiple Numbers**.
2. Show three ways to add recipients: phone contacts, recent successful numbers (up to four), or manual entry.
3. Request phonebook permission only if the phonebook option is selected.
4. For each recipient, collect/confirm the Nigerian phone number, network, and amount.
5. Detect network automatically when reliable; permit manual correction.
6. Show a matching phone contact name when available. If no contact match exists, ask for a transaction-context name before confirmation.
7. Prevent duplicate phone numbers within the same batch.
8. Recalculate the total after every edit.
9. If the total exceeds available wallet funds, immediately show the total, available balance, and shortfall; block submission of the entire batch. Do not recharge any recipient until the balance is sufficient.
10. Show a final review of all recipients, numbers, networks, amounts, total, and relevant fees if any.
11. Require biometric or six-digit PIN confirmation.
12. Submit one batch with a unique batch reference and unique identifiers for individual recharge operations.
13. Reserve the total amount atomically before dispatching provider requests.
14. Display each recipient's status independently as it changes.
15. Never treat submission/acceptance as success; success requires provider confirmation.
16. Wait for every item to reach a verified final outcome before declaring the batch complete or sending the final batch notification.

### 4.4 Handle pending, failed, or uncertain recharges
- **Successful:** record the provider-confirmed success; finalize the debit from the reserved funds; create receipt; update recent numbers.
- **Confirmed failure:** release the reservation/refund the relevant amount; record the confirmed outcome; do not add the number to recent numbers.
- **Pending/uncertain:** keep the relevant amount reserved; query provider status or process trusted webhooks; do not refund, mark successful, or issue a duplicate purchase while the result is uncertain.
- **App closes or loses connectivity:** persist batch identity and show current known statuses on reopen. Refresh status from the backend. Do not automatically resubmit the original batch.
- **Mixed outcome:** show a clear final batch summary with each recipient’s final status and amount.

### 4.5 View and share history
- Keep transaction history available from server-backed records, with cached history for offline viewing.
- Provide filters/search for recipient, phone number, date, network, amount, and status.
- Provide a receipt for each successful recharge and a batch summary.
- Use Android's share sheet to share a generated receipt/summary. Do not include credentials, session tokens, or wallet access.
- Ensure shared receipts expose only the details needed to explain the transaction.

### 4.6 Low-balance notifications
- Let the user set a threshold.
- Notify only on a crossing from at/above the threshold to below it.
- Suppress repeat alerts while the balance stays below the threshold.
- Re-arm the alert after the balance recovers to the threshold or above.

## 5. Functional requirements by module

### 5.1 Android client
- Home screen with hidden-by-default wallet balance, eye icon, and primary recharge action.
- Add Money screen with bank transfer and checkout choices.
- Recipient selection screen with phone contacts, recent four, and manual entry.
- Batch editor and review screen.
- Secure confirmation prompt.
- Batch progress and final summary screen.
- Deposit status/success screen.
- Transaction history, filters, receipts, and share actions.
- Settings for low-balance threshold, light/dark appearance, security, and account/phone recovery.
- Offline state indicator and clear handling for actions requiring connectivity.
- English strings externalized for future localization.

### 5.2 Backend API
- Authenticate accounts and authorized devices.
- Enforce one active phone per account.
- Maintain server-authoritative wallet balance and reservations.
- Create and verify deposits.
- Create batches and individual recharge transactions.
- Prevent duplicate requests using idempotency keys and database constraints.
- Validate recipient numbers, amounts, provider constraints, and available funds.
- Integrate with payment and airtime providers without exposing provider secrets to the client.
- Track provider statuses through server-side status queries and authenticated webhooks where supported.
- Reconcile uncertain transactions and deposits.
- Expose transaction history, receipts, batch status, and account/device management endpoints.
- Rate-limit sensitive endpoints and record security/audit events.

### 5.3 Persistence / data model concepts
The exact schema is a technical design task, but the model should represent at least:
- User/account and verified phone number.
- Authorized device/session.
- Wallet.
- Immutable wallet ledger entries.
- Wallet reservations/holds and their release/finalization.
- Deposit/payment transaction and provider reference.
- Recharge batch.
- Individual recharge transaction with recipient phone, optional transaction-context name, network, amount, status, provider reference, and timestamps.
- Provider webhook/event records with deduplication.
- User settings, including low-balance threshold and appearance preference.
- Audit/security events.

Do not treat a single mutable `balance` field as the only accounting record. A cached balance may be stored for performance, but it must be reconcilable to the ledger and reservations.

## 6. Money movement and transaction invariants

These are safety-critical requirements, not optional UI preferences.

1. **No unverified deposits:** credit wallet only after trusted server-side verification of successful payment.
2. **Exactly-once accounting effect:** duplicate callbacks, retries, or webhooks must not credit or debit twice.
3. **Atomic batch reservation:** verify available balance and reserve the full batch amount in one atomic database operation. If insufficient, reject the batch with no provider purchases started.
4. **No double-spend:** available balance equals authoritative wallet funds minus active reservations, according to the ledger model.
5. **Pending funds stay reserved:** uncertain airtime outcomes cannot release the amount prematurely.
6. **No blind retries:** a timeout is not proof of failure. Check the existing operation's status before considering any retry.
7. **Provider-confirmed success:** only provider-confirmed success finalizes a recharge as successful.
8. **Idempotent operations:** each deposit, batch, individual recharge, and webhook needs stable identifiers/deduplication.
9. **Auditability:** every wallet-affecting event has a reference, timestamp, amount, reason, and relationship to the originating transaction.
10. **Server authority:** client-side calculations improve UX but never authorize financial operations.
11. **Reconciliation:** background or scheduled processes must identify deposits/recharges stuck in intermediate states and reconcile them against provider records.
12. **Refund correctness:** release/refund only the amount tied to a confirmed failed item, once. Keep the accounting history; do not erase the original transaction.
13. **Batch versus item status:** the batch is an aggregate of individual items. A batch can have mixed outcomes; it must not falsely imply every item succeeded because one did.
14. **State transitions are controlled:** reject impossible status transitions and preserve an audit trail of status changes.

## 7. Security, privacy, and reliability requirements

### 7.1 Authentication and account security
- Phone-number registration with OTP verification.
- Biometric or six-digit PIN at app opening and batch confirmation.
- Do not store PINs in plaintext. Apply rate limiting, lockout/backoff, and secure verification.
- Use additional verification for PIN recovery and phone-number changes.
- Enforce one active authorized phone per account; revoke the old device when the replacement is authorized.
- Keep payment/airtime provider credentials exclusively on the backend or in an appropriate secret manager.
- Revoke sessions/device credentials during account recovery and suspicious activity.

### 7.2 Data protection
- Use encrypted transport (HTTPS/TLS) for all network traffic.
- Store sensitive device credentials using Android's appropriate secure storage mechanisms.
- Minimize locally cached data; protect private transaction details and avoid unnecessary retention.
- Do not show phone numbers or sensitive wallet details in lock-screen notifications.
- Do not request contacts permission until the user invokes contact selection.
- A contact name entered for a non-contact number is transaction context only, not a new address-book entry.
- Never include tokens, secrets, or private wallet controls in a shared receipt.

### 7.3 Operational reliability
- Use database transactions and constraints for wallet reservations, ledger posting, and idempotency.
- Apply timeouts, bounded retries for safe status checks, and backoff where appropriate.
- Distinguish provider outage, network failure, rejected transaction, and unresolved status.
- Log correlation IDs and provider references while avoiding secrets and unnecessary personal data.
- Monitor failed webhooks, delayed statuses, reconciliation mismatches, and repeated provider errors.
- Back up data and define a tested recovery procedure before production use.

## 8. UI and interaction guidelines

### 8.1 Home
- Light theme by default; dark theme available in settings.
- Wallet balance hidden by default with an eye control.
- Re-hide balance whenever the app is reopened.
- Prominent **Recharge Multiple Numbers** action.
- Add Money action.
- No recipient list on home.
- No disabled Data feature in the first release.

### 8.2 Amount and balance feedback
- Show naira amounts clearly and consistently.
- Recalculate batch total immediately after amount edits.
- On insufficient funds, show: batch total, available balance, and shortfall.
- Do not rely on color alone to communicate success, failure, or pending status; include text and accessible labels.

### 8.3 Status language
Use clear labels consistently:
- **Pending:** outcome not yet verified.
- **Processing:** provider operation is in progress, if supported by provider semantics.
- **Successful:** provider has confirmed success.
- **Failed:** provider has confirmed failure.
- **Needs review / delayed:** optional user-facing wording for a long-running uncertain operation, while the underlying status remains unresolved.

Never label an unverified request “Successful.” Avoid presenting a timeout as a confirmed failure.

### 8.4 Accessibility and usability
- Make controls readable and tappable on common Android screen sizes.
- Support Android font scaling where practical.
- Provide text labels and accessible descriptions for icons, including the balance eye control.
- Keep errors actionable: explain what happened and what the user can safely do next.
- Do not ask the user to repeat payment or recharge actions when the original outcome is uncertain.

## 9. Proposed technical architecture (not yet a locked decision)

The following is a pragmatic starting recommendation, not a claim that the product owner has finalized every technology.

### 9.1 Suggested stack
- **Android:** Kotlin + Jetpack Compose for a native Android interface.
- **Backend:** Go API, consistent with the owner's current learning direction.
- **Database:** PostgreSQL for durable account, ledger, reservation, deposit, batch, and audit records.
- **Architecture:** one modular backend application initially; avoid microservices, Kubernetes, and other unnecessary operational complexity for the first release.
- **Android local storage:** a local database/cache for recent numbers and permitted offline history; server remains authoritative.
- **Hosting:** managed hosting/database may reduce operational burden, but provider, price, backups, region, and production constraints must be evaluated before choosing.

### 9.2 Logical architecture

```text
Android app (fundMe)
    |
    | HTTPS API
    v
Go backend / application service
    |                |
    |                +--> Payment provider (deposits)
    |
    +--> PostgreSQL (accounts, ledger, reservations, transactions)
    |
    +--> Airtime provider (individual recharge operations)
```

Provider callbacks/webhooks should return to the backend, be authenticated and deduplicated, and trigger verified status transitions. The Android app must not call payment/airtime provider APIs with private provider credentials.

### 9.3 Provider selection checklist
Do not lock in a payment or airtime provider based only on a demo or API documentation. Verify:
- Nigerian account eligibility and onboarding requirements.
- Supported mobile networks and valid recharge denominations.
- Whether bulk recharge supports the needed network/recipient combinations.
- Idempotency support and provider transaction references.
- Status lookup APIs and webhook authentication/retry behavior.
- Settlement timing, fees, minimums/maximums, and refund/failure semantics.
- Uptime, support responsiveness, sandbox quality, and production access.
- Data protection, contractual terms, and any applicable regulatory obligations.
- Whether holding a user wallet balance requires a licensed/regulated partner or another compliant arrangement. Obtain qualified local legal/compliance advice before any public launch or handling of other users' funds.

## 10. Suggested implementation roadmap

The sequence below is a suggested dependency-aware plan. It is not a promise of dates or an instruction to skip design review.

### Phase 0 — Confirm technical and operational dependencies
- Evaluate payment and airtime providers.
- Confirm account eligibility, pricing, status lookup, idempotency, and sandbox access.
- Review the legal/compliance implications of an in-app wallet, especially before allowing other people to use it.
- Finalize the backend/API contract and database transaction model.
- Record chosen providers and technologies in the decision log.

**Exit criteria:** providers and their failure/status semantics are understood; architecture and data model are reviewed.

### Phase 1 — Project foundations
- Create Android and backend repositories/projects.
- Establish configuration management, environment separation, secret handling, linting, tests, and CI.
- Define API error format, request IDs, authentication model, and database migration process.
- Build basic app navigation and the initial home screen with mock data only.

**Exit criteria:** reproducible development setup; no production secrets in source control; basic automated checks run.

### Phase 2 — Account and device security
- Implement phone registration and OTP verification.
- Implement secure app opening with biometric/PIN.
- Implement device authorization and one-active-phone enforcement.
- Define secure phone-change, PIN-recovery, and lost-phone flows.

**Exit criteria:** account and device flows tested, including unauthorized device revocation and recovery edge cases.

### Phase 3 — Wallet ledger and deposit flow
- Implement ledger, available-balance calculation, reservations, and accounting references.
- Integrate one selected deposit method first; add the second method after the first is reliable.
- Verify payment server-side and make deposit credit idempotent.
- Implement deposit pending, success, interruption, and reconciliation flows.
- Add the deposit success screen and Add Money method chooser.

**Exit criteria:** duplicate callbacks cannot double-credit; interrupted deposits reconcile correctly; balance matches ledger.

### Phase 4 — Single airtime transaction vertical slice
- Integrate the airtime provider in a controlled test environment.
- Implement validation, idempotency, provider status lookup, and webhook processing if available.
- Test confirmed success, confirmed failure, timeout, delayed status, and provider outage.
- Do not build batch convenience before the single-item accounting lifecycle is safe.

**Exit criteria:** one recharge can be processed and reconciled without duplicate deductions or purchases.

### Phase 5 — Batch recharge
- Build recipient selection (phonebook, recent four, manual entry).
- Implement network detection/manual correction and per-recipient amount entry.
- Implement duplicate prevention, contact-name handling, and editable batch review.
- Enforce all-or-nothing preflight affordability and atomic reservation of the full total.
- Track each item independently and aggregate batch status.
- Implement confirmed-failure release, pending reservation, receipts, and final notification.

**Exit criteria:** mixed outcomes and interrupted batches are safe, traceable, and never blindly resubmitted.

### Phase 6 — History, receipts, offline behavior, and settings
- Implement searchable/filterable history and individual receipts.
- Implement shareable batch summaries through Android share sheet.
- Add cached history/recent numbers and stale-balance warning.
- Add low-balance threshold and crossing-based notification logic.
- Add dark mode and localization-ready strings.

**Exit criteria:** offline viewing is clear and safe; history matches backend records; notifications obey the no-repeat rule.

### Phase 7 — Hardening and release readiness
- Security review and dependency updates.
- Automated unit, integration, and end-to-end tests.
- Test concurrent batches, duplicate requests, delayed webhooks, database failures, and network loss.
- Verify backups/restoration, monitoring, alerting, and operational runbooks.
- Conduct a limited controlled release before broad use.

**Exit criteria:** critical financial safety tests pass; support/recovery procedures exist; no unresolved critical security or accounting defects.

## 11. Minimum test matrix

| Scenario | Expected behavior |
|---|---|
| Deposit provider confirms success once | Wallet credited once; success screen shown. |
| Duplicate payment callback/webhook | No second credit; duplicate recorded/ignored safely. |
| Bank debits but app loses connection | Deposit remains pending until provider verification; no blind repeat payment prompt. |
| Payment provider reports failure | No wallet credit; clear failed status and reference. |
| Batch total exactly equals available balance | Batch can proceed if provider limits permit. |
| Batch total exceeds available balance | Whole batch blocked before any provider recharge; show total, balance, and shortfall. |
| Two simultaneous batches compete for funds | Atomic reservation prevents overspending. |
| Airtime provider confirms success | Item marked successful; reservation finalized; receipt and recent-number update created. |
| Airtime provider confirms failure | Only that item's reserved amount is released/refunded once. |
| Airtime request times out | Item remains unresolved/reserved until status is verified; no blind duplicate purchase. |
| Webhook arrives twice or out of order | Deduplicate and enforce valid state transitions. |
| App closes during batch | Reopen shows known statuses and refreshes; batch is not resubmitted. |
| Same number added twice to one batch | Warn and prevent duplicate. |
| Same number used in a later batch | Allowed. |
| Contact permission denied | Manual entry and recent numbers remain usable; explain why contact selection is unavailable. |
| Number has no phone contact match | Ask for transaction-context name before confirmation; do not add a saved contact. |
| Offline app launch | Show cached data and stale-balance warning; prevent funding/recharge. |
| Balance below threshold | One alert on crossing below; no repeated alerts until recovery and a new crossing. |
| Replacement phone authorized | Old phone access revoked; new device goes through required verification. |
| Balance eye was left open before closing app | Balance is hidden on next app opening. |
| Critical security update available | Notify user; follow the chosen update policy without silently inventing forced-update behavior. |

## 12. Acceptance criteria for the first release

The first release should not be considered ready until:
- A user can register and securely open the app.
- The account is limited to one active authorized phone.
- A user can fund the wallet using the initially selected, verified deposit method.
- Every deposit is credited only after trusted verification and only once.
- The app can prepare a multi-recipient airtime batch and show an accurate total.
- An unaffordable batch is blocked completely before any recharge starts.
- A submitted batch reserves funds safely and tracks each item separately.
- Success, failure, and pending outcomes are distinguished correctly.
- Confirmed failed items are released/refunded exactly once; uncertain items stay reserved.
- Closing/reopening the app never triggers duplicate recharges.
- Receipts, batch summaries, history, and recent-four behavior match the confirmed requirements.
- Offline mode is informative but cannot initiate financial actions or authorize spending from stale balance.
- Sensitive details are protected in storage, transport, logs, and notifications.
- Automated tests cover the critical financial invariants and failure paths.

## 13. Decision governance and change control

- Treat the **Confirmed product decisions** section as the baseline.
- Do not change money movement, transaction-state semantics, contact handling, or authentication behavior without explicit review.
- Keep technical proposals separate from confirmed product requirements.
- When a decision changes, record: decision ID, date, previous behavior, new behavior, reason, impact, and who approved it.
- Any change to wallet accounting, provider integration, or security must include tests for duplicate requests, pending outcomes, and recovery.
- If a provider cannot support a required safety property, document the gap and select a different design/provider rather than weakening the requirement silently.

## 14. Decision log / items still to finalize

These items are intentionally **not marked as decided**:
1. Final Android/backend/database hosting choices.
2. Payment provider and airtime provider.
3. Which funding method is implemented first (bank transfer or checkout), based on provider and safety evaluation.
4. Exact minimum/maximum deposit and recharge amounts, fees, and provider-specific rules.
5. Final API contract, database schema, and detailed status state machine.
6. Final app logo, colors, typography, and visual identity.
7. Detailed OTP/PIN recovery policies, rate limits, and account-recovery verification steps.
8. Applicable legal/compliance requirements for the wallet model and whether the initial operating model requires a licensed partner.
9. App distribution and update delivery method.

Do not interpret this list as a request to reopen product decisions already settled above. It is a boundary between confirmed product behavior and technical/provider choices that require evidence or implementation design.

---

**End of document.**  
Use this as the shared baseline for co-development. When implementation begins, keep code, tests, API contracts, and deployment notes aligned with these requirements.
