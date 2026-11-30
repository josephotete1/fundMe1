# Email registration and sign-in

fundMe uses email verification for registration, sign-in, PIN recovery and recovery-code replacement. Termii is disabled in the Render and production templates.

## Account and wallet flow

1. Choose **Get Started** and enter your name, email and Nigerian contact phone number.
2. Enter the six-digit email code, create a six-digit PIN, and save the recovery code shown once.
3. Registration creates the account, verified email, wallet, preferences and authorized device in one transaction. Production wallets start at **₦0**.
4. Open **Wallet → Fund Wallet**. Your verified email is prefilled for the receipt. Flutterwave checkout and server verification must succeed before the wallet receives a credit.

Signing in on a new session needs the verified email, a fresh code and the existing PIN. A remembered session opens with an online PIN check. Recovery needs an email code, the saved recovery code and a new PIN; it revokes previous sessions and rotates the recovery code. If the PIN is still known, **Replace Recovery Code** uses email verification plus that PIN.

## Gmail or another authenticated SMTP mailbox

For a self-hosted installation with outbound SMTP access, set `FUNDME_EMAIL_PROVIDER=smtp` in private `backend/.env`. Set `FUNDME_EMAIL_FROM` to the mailbox and display name, and `FUNDME_SMTP_USERNAME` to the mailbox login. For Gmail, use `FUNDME_SMTP_HOST=smtp.gmail.com`, `FUNDME_SMTP_PORT=465`, and a Google app password in `FUNDME_SMTP_PASSWORD`. Google requires two-step verification and an account eligible for app passwords. [Google app passwords](https://support.google.com/accounts/answer/185833)

The SMTP adapter uses TLS on port 465 or STARTTLS on 587. An SMTP rejection invalidates the verification challenge. Render Free blocks outbound SMTP on these ports, so its Blueprint uses Resend over HTTPS. [Render free service limits](https://render.com/docs/free#free-web-services)

After configuring the Gmail host, port and username, open Google App Passwords while signed into that mailbox and create an entry named `fundMe`. Run this command from the repository root in your own terminal. The prompt hides the 16-character value. The command checks the login directly with Gmail and saves the accepted password in the private environment file with owner-only permissions. This check sends no email. [Google App Passwords](https://myaccount.google.com/apppasswords)

```sh
venv/bin/python -m fundme.live gmail-password
```

## Resend delivery

The email adapter uses [Resend](https://resend.com/docs/api-reference/emails/send-email). A Resend API key and a permitted sender are required. The free plan currently includes 3,000 emails per month, limited to 100 per day; review [current pricing](https://resend.com/pricing) and delivery limits before launch. No email subscription has been purchased and no real verification message has been sent from this workspace.

For personal use without a domain, set `FUNDME_EMAIL_FROM=onboarding@resend.dev` and register in fundMe using your own Resend account email. Resend only permits its default sender to send to that address. To send verification emails to anyone else, follow the verified-domain setup below. This is a provider restriction; the app still requires the actual delivered code.

Add a domain or sending subdomain in Resend, publish the exact DNS records it supplies, and wait for verification. Create an API key permitted to send from that domain. Supply these settings through Render's private configuration or a private backend environment file:

```dotenv
FUNDME_EMAIL_PROVIDER=resend
FUNDME_RESEND_API_KEY=
FUNDME_EMAIL_FROM="fundMe <verify@your-verified-domain.com>"
FUNDME_TERMII_API_KEY=
```

Use the real key and sender privately. The sender above is a placeholder. Shell environment files need the quotes around the sender; Render's value field should contain the sender without surrounding quotes. Configure an independent `FUNDME_AUTH_SECRET` of at least 32 characters; the Render Blueprint generates one. Preserve existing Flutterwave credentials when adding these settings.

`python -m fundme.live` reads the private `backend/.env` file. Direct Uvicorn commands require environment variables; the [Render setup](render.md) supplies the values to both API and worker. The mobile app never receives the Resend key. Settings validation checks configuration at startup; delivery still requires successful provider acceptance and an actual inbox check on the target installation.

## Local verification and compatibility

Normal local startup uses real email delivery. Read the six-digit code in the inbox for the address used during registration; it is not printed in the terminal. Fixed verification codes are restricted to isolated automated tests. Incomplete live email configuration stops startup.

`GET /v1/auth/options` advertises available channels. Email is preferred, and the client offers phone verification only when the server supports it. Email sign-in/recovery requests omit the contact phone; the server binds them to the already verified email account. Unknown emails receive the same challenge response without sending mail or issuing a redeemable code.

Old phone-only accounts and their wallets are preserved. They retain phone sign-in where that channel is available. Reusing their phone number in a new email registration cannot claim or merge the old account. This release does not implement changing or linking an email on an existing account. The hosted production database starts separately from local sample wallets.

## Verification controls

Codes are HMAC-hashed, expire after five minutes, allow five attempts and are single use. Resending invalidates earlier codes for the same identity and purpose. Durable limits apply to normalized email/phone identities and client IPs. Email comparison is case insensitive. The contact phone on an email registration is not treated as verified proof of identity.

Resend requests use a challenge-specific idempotency key and localized English/French plain text. Transport failures and malformed acceptance responses consume the challenge and return a localized delivery error. Provider credentials and real-delivery codes never enter application logs. Tests cover these contracts with intercepted HTTP; actual delivery acceptance remains an external setup step.
