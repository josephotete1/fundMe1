# fundMe code documentation

Suppose you enter ₦250.50 in **Fund Wallet**. Where does that number go, and which line of code actually changes your balance? Open the files below in order. The same route through a screen, an API endpoint, a service and a database shows up elsewhere in fundMe.

## Start at the screen

Expo starts at `mobile/index.ts`, where `registerRootComponent(App)` tells it which React component to draw. In `App()`, look for `session.unlocked`. The surrounding conditions select the welcome, authentication, recovery-code or signed-in view. Once signed in, `Workspace()` owns the current route and the draft list of recharge recipients. Its `switch (route.name)` is a quick way to find the component behind any screen. [Entry point](../mobile/index.ts) · [App and Workspace](../mobile/App.tsx)

On Home, `onAddMoney` is a **prop**, a value passed from a parent component to a child. Here the value is a function. Pressing the button calls that function. Follow it back to `Workspace()` and you will see it sets the route to `wallet`. At this point the user has opened a form. Their balance is still the same. Some components call the wallet state prop `demo` for historical reasons. Follow the assignment in `Workspace()` to see its source, `useWallet()`. [HomeScreen](../mobile/src/screens/HomeScreen.tsx) · [Wallet state](../mobile/src/useWallet.ts)

### How to read FundingScreen.tsx

Read the functions first, then the JSX at the bottom. JSX is the markup-like part of a React component that describes what to display. A button's `onPress` points back to the function that runs when someone taps it. [FundingScreen](../mobile/src/screens/FundingScreen.tsx)

| Find this block | What it does |
| --- | --- |
| `DepositRow` and `PaymentHelp` | Render one stored deposit and actions for its reference. The email action appears when the server supplies a support address. |
| `useState` calls | Hold what the screen needs to draw. `amount` is the text in the input, `attempt` is the request saved on the device, and `intent` is the payment record received from the server. Calling a setter asks React to draw again. |
| `useRef` calls | Keep values between renders. For example, `action.current` changes immediately when a tap starts, so a second tap cannot start the same operation while the first is waiting. |
| `refresh()` | Reads deposit history and looks up the saved attempt. The cursor marks where the next history page starts. An automatic refresh preserves older pages the user has already opened. |
| The first `useEffect` | Runs when the screen opens or its storage key or refresh function changes. It restores the saved attempt, reads its status, and arranges periodic and foreground refreshes. Its cleanup removes the timer and listener when the effect ends. |
| `create()` | Validates the inputs, saves a request key, sends the request and shows the returned intent. A lost response leaves the saved key available for a retry. |
| `clearAttempt()` and `reset()` | Clear the device's saved request so the user can enter another payment. The earlier deposit still exists in the server's history. |
| `check()` and `openCheckout()` | Refresh the current record or ask the server to recheck the payment. Opening checkout hands the approved HTTPS link to the browser. |
| `return <Page …>` | Renders the balance, form, status, history and relevant actions from the state above. For example, the Flutterwave button appears once a pending intent has a checkout URL and funding is available. |

## Follow ₦250.50 through checkout

**1. Convert the amount.** The input begins as the string `"250.50"`. In `parseAmount()`, the regular expression captures `"250"` and `"50"`. The function multiplies the whole naira by 100 and adds the fractional digits. The result is the integer `25050` kobo. Typing `"250.5"` gives the same result because `padEnd(2, '0')` fills the second digit. Three decimal places produce `null`, which the screen handles as an input error. [Amount parsing](../mobile/src/domain.ts)

**2. Give the request an identity.** `create()` saves the amount, receipt email and a random key in protected storage before calling `api.createFunding()`. The client sends the integer in a JSON body and the key in an HTTP header named `Idempotency-Key`. *Idempotent* means that repeating this request with the same key and details has the same financial effect as sending it once. If the network drops after the server saves it, the device can look it up. [Funding screen](../mobile/src/screens/FundingScreen.tsx) · [API client](../mobile/src/api.ts) · [Protected storage](../mobile/src/protectedStorage.ts)

**3. Accept the request.** Search for `@router.post("/funding")`. This Python decorator connects the function below it to `POST /v1/funding`. FastAPI validates the body against `FundingInput`. The `user` dependency supplies the authenticated account, which determines the wallet. The endpoint passes the data to `FundingService.create()` and returns HTTP 201 for a new intent or 200 for a matching repeat. [Funding endpoint](../backend/src/fundme/production_api.py) · [Account dependencies](../backend/src/fundme/account_api.py)

**4. Save the intent and the work it needs.** In `FundingService.create()`, the first query searches for this wallet and key. An existing request with different details gives a conflict. For a new request, the service checks funding availability, inserts a row with status `created`, and queues two jobs. The `checkout` job requests a link. The delayed `funding_verify` job checks the payment. These writes share a **transaction**, so they commit together or roll back together. If the API stops after committing, the jobs are still in the database. [Funding service](../backend/src/fundme/funding.py) · [Database transactions](../backend/src/fundme/database.py)

**5. Open Flutterwave.** A **worker** is a separate process that handles jobs stored by the API. `Worker.run_once()` records that it is running and claims one job. `Worker.checkout()` calls `Flutterwave.create_checkout()` with the amount, customer details and the server's payment reference. The adapter checks the returned URL. The worker saves it and moves a newly created intent to `pending`. The screen's next status read can now show **Open Flutterwave Checkout**. [Worker](../backend/src/fundme/worker.py) · [Flutterwave adapter](../backend/src/fundme/providers.py)

**6. Verify what happened.** A checkout return brings the customer back to the app. A **webhook** is a separate HTTP message sent by Flutterwave to the backend. For a matching payment, either path can schedule verification. `verify_deposit()` queries Flutterwave and checks its response against the expected transaction details, including the reference, currency, configured merchant and amount. A successful match produces a `DepositProof`. A pending result can be checked later. Conflicting evidence goes to review. [Return and webhook endpoints](../backend/src/fundme/production_api.py) · [Verification rules](../backend/src/fundme/providers.py)

**7. Credit once.** The balance-changing statement is the `INSERT INTO ledger_entries` in `FundingService.credit()`. A **ledger entry** records an increase or decrease in a wallet. This method checks whether the deposit or provider transaction has already been used. On the first valid credit it writes the positive entry, stores the verification evidence and marks the intent `credited`, all in one transaction. The database creates two opposite accounting postings for the entry. When the screen sees `credited`, it refreshes the wallet. Starting from zero with no reservations, the customer now sees ₦250.50. [Credit transaction](../backend/src/fundme/funding.py) · [PostgreSQL accounting rules](../backend/src/fundme/postgres/002_finance.sql) · [Wallet balance query](../backend/src/fundme/service.py)

Three identifiers travel through this flow. The **request key** lets the device retry its submission. The **payment reference** is generated by fundMe and sent to Flutterwave as `tx_ref`. The **provider transaction ID** comes from Flutterwave and is recorded with the verified credit. Follow each one through `create()` and `credit()` to see which duplicate each check catches.

### Read one Python block line by line

This excerpt comes from `create_funding()`. It is the point where a Python result becomes an HTTP response. [Endpoint source](../backend/src/fundme/production_api.py)

```python
result, created = request.app.state.funding_service.create(
    user.account_id, idempotency_key, body.amount_minor, str(body.email)
)
response.status_code = 201 if created else 200
return result
```

- The first two lines are one function call. The open parenthesis lets Python continue onto the next line. The service receives the signed-in account ID, the request key, the amount in kobo and the validated email as text.
- The service returns a pair. Python puts the public payment record in `result` and the true-or-false value in `created`. Look for `return self.public(prior), False` inside the service to see what a retry returns.
- The third line sets the HTTP status. The fourth returns the payment record, which FastAPI sends as JSON. The client can use the same code to display either response.

## Read the other major flows

| Feature | Blocks to follow | What to watch for |
| --- | --- | --- |
| Registration and unlocking | [AuthScreen](../mobile/src/screens/AuthScreen.tsx) → [useSession](../mobile/src/session.ts) → [AuthService](../backend/src/fundme/auth.py) | `request_code()` creates an expiring challenge. `finish()` checks the submitted code and handles the requested operation. On registration it creates the account, wallet and session. Unlocking a remembered session checks the PIN with the server. |
| Verification email | [Email delivery](../backend/src/fundme/email_delivery.py) → [delivery tests](../backend/tests/test_email_auth.py) | `send_verification()` builds the subject and message in the chosen language. The provider setting selects an HTTPS request to Resend or a TLS connection to an SMTP mail server. Look back in `request_code()` to see how a failed delivery consumes the challenge. |
| Buying airtime | [Compose](../mobile/src/screens/ComposeScreen.tsx) → [Review](../mobile/src/screens/ReviewScreen.tsx) → [SubmissionController](../mobile/src/submission.ts) → [WalletService](../backend/src/fundme/service.py) | The editor builds recipients. Confirmation binds approval to the batch. `create_batch()` reserves money for each recipient. A verified success records a debit and captures its reservation. A verified failure releases the reservation. An uncertain delivery keeps the money reserved. |
| Recovery after a lost purchase response | [RecoveryScreen](../mobile/src/screens/RecoveryScreen.tsx) → [SubmissionController](../mobile/src/submission.ts) | `recover()` reads by the saved key. An explicit `retry()` reuses that key and requests fresh authorization. This screen concerns a recharge submission. Account and PIN recovery starts in AuthScreen. |
| History and receipts | [HistoryScreen](../mobile/src/screens/HistoryScreen.tsx) → [useHistory](../mobile/src/useHistory.ts) → [timeline](../backend/src/fundme/timeline.py) | Filters and the cursor go to the server. The timeline combines deposits and batches in date order. Opening a batch leads to its individual recharge results and receipts. |
| Appearance and language | [Theme](../mobile/src/theme.ts) → [shared UI components](../mobile/src/ui.tsx) · [layout](../mobile/src/layout.tsx) · [strings](../mobile/src/strings.ts) | Start in the theme to change a shared color. Follow it into a button or field to see where it is drawn. Layout selects phone or desktop arrangements. English and French catalogs supply the labels. |
| Profile and device settings | [SettingsScreen](../mobile/src/screens/SettingsScreen.tsx) · [device confirmation](../mobile/src/deviceConfirmation.ts) · [biometrics](../backend/src/fundme/biometrics.py) · [push](../backend/src/fundme/push.py) | Follow each button's handler. For biometric purchase approval, Android signs a server challenge and the backend verifies the signature against the enrolled public key. |
| Starting the live app | [Live launcher](../backend/src/fundme/live.py) → [hosting](../backend/src/fundme/hosting.py) → [supervisor](../backend/src/fundme/supervisor.py) · [API setup](../backend/src/fundme/api.py) | `check` validates settings locally. `start` also prepares PostgreSQL and launches the API and worker with restricted database credentials. The API serves requests while the worker processes queued jobs. |

To see how an airtime reservation changes the numbers, take the ₦250.50 wallet above and reserve ₦100. The ledger balance is still ₦250.50, the reservation is ₦100 and the available balance is ₦150.50. If delivery succeeds, the ledger balance becomes ₦150.50 and the reservation closes. If delivery fails, the reservation closes and ₦250.50 becomes available again. Read the two sums in `_wallet()` beside the success and failure branches of `record_verified_outcome()`. [Wallet service](../backend/src/fundme/service.py)

### Read a form handler in TypeScript

Open `AuthScreen` and find its `async function request()`. This short function shows a pattern used by several screens. [Registration form](../mobile/src/screens/AuthScreen.tsx)

1. The first `if` statements are **guards**. Each can return early, for example when someone enters an invalid address. In that case the form shows an error and the API call is skipped.
2. `setBusy(true)` asks React to redraw the form in its waiting state. Inside `try`, `await session.requestCode(...)` waits for the server's response while the interface remains responsive.
3. On success, `setChallenge(...)` stores the server's challenge, `setCode('')` empties the input for the incoming code, and `setCooldown(60)` starts the resend timer. Follow the `useEffect` above the handler to see where that number decreases once per second.
4. If the request throws an error, control jumps to `catch`, which sets the message the user sees. The `finally` block clears the busy state on either path so the user can continue.

### Read the database and worker blocks

In `Database.transaction()`, the line `yield connection` is where the caller's `with` block runs. When the caller finishes normally, the next line commits its changes. If an exception escapes the block, the database rolls them back and `raise` passes the error back to the caller. That is how a failure between the ledger insert and the evidence insert undoes both changes. [Transaction implementation](../backend/src/fundme/database.py)

In `JobQueue.claim()`, a worker picks a job, writes a temporary ownership token and sets its expiry time. This period is called a **lease**. If the process stops, another worker can claim the expired job. In `finish()`, look at the call to `owns()`. An older worker that wakes up after the takeover cannot overwrite the new worker's result. [Job queue](../backend/src/fundme/jobs.py)

When reading the SQL files, `CREATE TABLE` defines the shape of a stored record. `UNIQUE` prevents repeated values or combinations of values. `REFERENCES` connects a row to another record, and a `TRIGGER` runs automatically on a database event. For example, search for `ledger_balanced_postings` to see why the Python credit method inserts one ledger entry while its test finds two accounting postings. [PostgreSQL schema](../backend/src/fundme/postgres/002_finance.sql)

### How the public URL and email password are used

The public URL answers “Where can Flutterwave reach this running backend?” The payment adapter takes `public_api_url`, adds `/v1/payments/return`, and includes that address in its request to create a checkout. Separately, the merchant dashboard uses the public URL with `/v1/webhooks/flutterwave` for server-to-server notifications. A tunnel forwards HTTPS requests at the public address to the local API. The tunnel and the backend must both be running. [Checkout request](../backend/src/fundme/providers.py) · [Routes handling those requests](../backend/src/fundme/production_api.py)

The Gmail password answers a different question: “May this backend send a verification code from this mailbox?” In `set_gmail_password()`, the first block checks that input is coming from a terminal. The next reads the configured Gmail host, port and username. The hidden prompt accepts the app password Google issued. `authenticated_smtp()` establishes a TLS connection and tries the mailbox login. Only after Gmail accepts it does the last block replace the password setting in the private file. During registration, `send_verification()` uses those settings to deliver the code. [Setup command](../backend/src/fundme/live.py) · [Email delivery](../backend/src/fundme/email_delivery.py)

## Try the code without moving money

With the project dependencies installed, run these from the repository root. The Python example selects a temporary SQLite database and intercepts Flutterwave requests in the test process.

```sh
(cd mobile && node --test --test-isolation=none --test-name-pattern='decimal inputs' tests/domain.test.mjs)
venv/bin/python -m pytest -v backend/tests/test_provider_api.py -k 'checkout_callback and sqlite'
```

In the Python test, find `state["paid"] = True`. Read the balance assertions immediately before and after that line. Accepting the webhook still leaves the balance at zero. After the worker retrieves successful verification, the balance is 20,000 kobo. The last database assertions count one ledger entry and two postings. Those assertions let you check your understanding by running the code. [Amount test](../mobile/tests/domain.test.mjs) · [Checkout and credit test](../backend/tests/test_provider_api.py)

For a first debugging exercise, find the HTTP request made when `refresh()` looks up a saved key. Predict whether opening, closing and reopening Wallet can create a second deposit. Then follow `fundingByKey()` into `lookup_funding()` and look at the SQL it executes. [Client lookup](../mobile/src/api.ts) · [Server lookup](../backend/src/fundme/production_api.py)
