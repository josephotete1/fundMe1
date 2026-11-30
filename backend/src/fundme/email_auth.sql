-- Older accounts can keep using phone sign-in. Only populated email addresses must be unique.
ALTER TABLE accounts ADD COLUMN email TEXT;
ALTER TABLE accounts ADD COLUMN email_verified_at TEXT;
CREATE UNIQUE INDEX accounts_email_unique ON accounts(lower(email)) WHERE email IS NOT NULL;
ALTER TABLE otp_challenges ADD COLUMN email TEXT;
CREATE INDEX otp_challenges_email ON otp_challenges(email, purpose);
PRAGMA user_version = 7;
