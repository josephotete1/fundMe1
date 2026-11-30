-- Account identity and credential hashes are stored separately from sessions on individual devices.
CREATE TABLE IF NOT EXISTS accounts (
    id TEXT PRIMARY KEY,
    phone_number TEXT NOT NULL UNIQUE,
    name TEXT NOT NULL,
    pin_hash TEXT NOT NULL,
    recovery_hash TEXT NOT NULL,
    active_device_id TEXT NOT NULL,
    created_at TEXT NOT NULL
);
-- Revocation records when a device lost authority to act for this account.
CREATE TABLE IF NOT EXISTS devices (
    account_id TEXT NOT NULL REFERENCES accounts(id),
    device_id TEXT NOT NULL,
    name TEXT NOT NULL,
    authorized_at TEXT NOT NULL,
    revoked_at TEXT,
    PRIMARY KEY (account_id, device_id)
);
-- Look up a session by its token hash and check expiry and revocation before accepting it.
CREATE TABLE IF NOT EXISTS sessions (
    token_hash TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(id),
    device_id TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    revoked_at TEXT,
    FOREIGN KEY (account_id, device_id) REFERENCES devices(account_id, device_id)
);
-- A challenge ties a code to one purpose and records expiry, attempts and consumption.
CREATE TABLE IF NOT EXISTS otp_challenges (
    id TEXT PRIMARY KEY,
    phone_number TEXT NOT NULL,
    purpose TEXT NOT NULL CHECK(purpose IN ('register', 'signin', 'recover')),
    code_hash TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    consumed INTEGER NOT NULL DEFAULT 0
);
-- Persist rate limits so a process restart cannot reset the number of recent attempts.
CREATE TABLE IF NOT EXISTS auth_limits (
    subject TEXT PRIMARY KEY,
    window_start INTEGER NOT NULL,
    attempts INTEGER NOT NULL
);
-- A short-lived approval is bound to the requested batch and consumed when the batch is created.
CREATE TABLE IF NOT EXISTS confirmations (
    token_hash TEXT PRIMARY KEY,
    account_id TEXT NOT NULL REFERENCES accounts(id),
    device_id TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    expires_at INTEGER NOT NULL,
    consumed INTEGER NOT NULL DEFAULT 0
);
PRAGMA user_version = 2;
