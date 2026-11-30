**fundMe application assessment — 20 November 2026**

fundMe is a well developed MVP with a clear purpose: recharge several Nigerian phone numbers in one batch. The interface is consistent, and the financial design includes meaningful protections against duplicate purchases and incorrect wallet credits. It is not ready for a public launch with real customer money: two recovery flows can strand users, the current checks are not all green, and provider, hosting, and Android acceptance remain incomplete.

This assessment covers the current working tree, including existing uncommitted changes. It includes source review, current browser screenshots, automated checks, and isolated reproductions. No live payment, email, airtime purchase, deployment, or native device acceptance was performed.

| Area | Assessment |
| --- | --- |
| Product and interface | Clear batch-recharge purpose, consistent branding, useful review and result screens, and an effective desktop layout. |
| Core user journey | Ordinary flows are well developed; rejection and recovery paths need repair. |
| Financial correctness | Strong foundations: integer money, atomic reservations, immutable verified credits, durable jobs, and reconciliation after uncertain provider responses. |
| Account security | Argon2 PIN hashes, expiring sessions, device revocation, bound single-use confirmations, cookie origin checks, and encrypted caches are implemented. Native and independent security acceptance remain outstanding. |
| Release readiness | Incomplete configuration and real provider acceptance; current backend and browser checks expose test defects. |
| Performance and capacity | Suitable capacity has not been established. Database connection churn, shared write serialization, and startup assets deserve measurement. |

The most important defects affect recovery and release checks:

1. **High priority: a rejected funding request can permanently lock the payment form.** The form saves its request before dispatch, which protects against duplicate payments. However, every failure leaves that saved attempt in place. For example, `adeola..test@example.com` passes the client email regex but is rejected by the backend's email validation. After the resulting `422 invalid_request`, the amount and email become read-only, and the user cannot start another payment because resetting requires a funding intent that was never created. Reopening restores the same invalid attempt. Clear the journal after a proven validation rejection and let the user correct the input; retain the identity for genuinely uncertain responses. See [FundingScreen.tsx](/home/recoding/fundMe/mobile/src/screens/FundingScreen.tsx:104), its [error handling](/home/recoding/fundMe/mobile/src/screens/FundingScreen.tsx:114), and the [locked fields](/home/recoding/fundMe/mobile/src/screens/FundingScreen.tsx:171).

2. **High priority: selecting an unavailable network can block every subsequent recharge.** The server advertises `available_networks`, but the recipient editor displays all four fixed network choices. When a network lacks a configured biller, the server returns `503 airtime_network_unavailable` before creating a batch. The submission controller preserves that rejected request; a lookup returns no batch, and a corrected submission is blocked by the saved identity. A targeted controller reproduction confirmed this behavior. Filter and validate choices against the advertised networks, and give definite server rejections a recovery contract that permits correction without weakening protection for uncertain purchases. See [ComposeScreen.tsx](/home/recoding/fundMe/mobile/src/screens/ComposeScreen.tsx:194), the [server rejection](/home/recoding/fundMe/backend/src/fundme/account_api.py:305), and [SubmissionController](/home/recoding/fundMe/mobile/src/submission.ts:76).

3. **Medium priority: the backend release check has a database-initialization defect.** `test_installed_api_never_exposes_simulator_or_creates_sample_wallet` queries `wallets` after requests that do not initialize the database. It fails with `sqlite3.OperationalError: no such table: wallets`. A separate check that first requests database readiness passes and confirms zero wallets. Initialize the database before the assertion so this release guard runs correctly. See [test_live.py](/home/recoding/fundMe/backend/tests/test_live.py:89).

4. **Medium priority: the browser simulator helper does not satisfy cookie authorization.** The helper posts through `page.request` without an `Origin` header. The fixture endpoint uses the normal account principal, which rejects unsafe cookie-authenticated requests without an allowed origin. This explains the failed successful-response assertion in the reference-screen scenario. Supply the local test origin in the helper rather than weakening the API's origin checks. See [fundme.spec.ts](/home/recoding/fundMe/mobile/e2e/fundme.spec.ts:13) and [account_api.py](/home/recoding/fundMe/backend/src/fundme/account_api.py:69).

The review screen shows the batch total, available money, and funds remaining after reservation. Mixed results distinguish charged, released, and still-reserved amounts. This is useful financial feedback. Desktop navigation and paired panels work well in the current screenshots, and the browser checks exercise resizing, dark appearance, and accessibility. English/French catalogs include money, errors, receipts, and recovery text.

The backend verifies provider amount, reference, currency, and merchant before crediting a wallet. Durable checkout and purchase identities survive interruption. Airtime dispatch markers are committed before provider calls, and uncertain purchases are reconciled instead of blindly resubmitted. Restored stores have a spending hold. These choices address real payment failure modes.

The local `fundme.live check` reports missing `FUNDME_PUBLIC_API_URL`, `FUNDME_RESEND_API_KEY`, and `FUNDME_EMAIL_FROM`. Airtime provider mappings and push delivery are not enabled in the local private configuration. The repository also records outstanding merchant/Bills acceptance, HTTPS callback checks, settlement and dispute procedures, off-host backup operation, and compiled/signed Android device acceptance. These are documented dependencies, not verified production capabilities. See [implementation status](/home/recoding/fundMe/docs/implementation-status.md:8).

Users whose payments remain pending or require review need a clear way to contact support with their reference. The funding screen currently offers checking or starting another payment. Add a support path, a direct funding action when a draft has insufficient balance, and an explanation on the recipient screen when provider unavailability disables Review. Review small secondary text on real Android devices with increased font size and TalkBack.

PostgreSQL opens a fresh connection for each transaction and uses one advisory lock for all writes. Even authenticated reads update a durable rate limit under that shared lock, while the client polls the wallet every 20 seconds. Measure API latency and worker progress together on the intended host before promising capacity; use those results to guide pooling and lock changes. The web export also contains approximately 904 KB of JavaScript and 2.1 MB of font assets before transfer compression. Measure startup on a slower mobile connection and consider font subsetting or fewer weights. These are capacity concerns, not measured outages. See [database.py](/home/recoding/fundMe/backend/src/fundme/database.py:64), its [write lock](/home/recoding/fundMe/backend/src/fundme/database.py:164), and [App.tsx](/home/recoding/fundMe/mobile/App.tsx:44).

The checks produced these results:

| Check | Result |
| --- | --- |
| Backend suite | 161 passed, 1 failed, 26 skipped. The failure is the initialization test above. PostgreSQL integration cases were not exercised. |
| Python lint and formatting | Passed; 42 files formatted correctly. |
| TypeScript | Passed. |
| Client unit tests | All 23 passed. |
| Web export | Passed for the isolated browser bundle. |
| Android export | Passed for JavaScript and assets; this is not APK/AAB or device validation. |
| Browser scenarios | Ten distinct scenarios passed across isolated runs. The desktop scenario passed on its own after an initial Axe timeout during the Android build. The reference scenario failed at the simulator helper's successful-response assertion; the origin defect was separately confirmed. The full suite did not finish in a single run. |
| Targeted backend reproductions | Both passed: readiness initializes an empty store, and the cookie-authenticated simulator POST requires an allowed origin. |
| Targeted client reproductions | Confirmed: a rejected funding form retains read-only fields without a reset action; an unadvertised network remains selectable; its rejected submission prevents a corrected batch. |

Repair the two user-blocking recovery flows and the release checks first. Then validate registration, verified deposits, successful/failed/mixed airtime batches, and delayed results on the configured provider installation. Complete support, operational, and Android acceptance before opening to real customers. A small pilot should measure onboarding completion, time to the first recharge, batch success, and how quickly pending payments are resolved.
