import { spawn } from 'node:child_process';
import { existsSync, mkdtempSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { createServer } from 'node:net';
import { join } from 'node:path';
import { fileURLToPath } from 'node:url';

const root = fileURLToPath(new URL('../../', import.meta.url));
const port = 18081;
const directory = join(root, 'mobile/dist/e2e');
const localPython = join(root, 'venv/bin/python');
const python = process.env.FUNDME_E2E_PYTHON || (existsSync(localPython) ? localPython : 'python3');
// Allocate a fresh temporary wallet database for each run of the browser tests.
const databaseDirectory = mkdtempSync(join(tmpdir(), 'fundme-browser-test-'));
const children = [];
let stopping = false;

function stop(code = 0) {
  if (stopping) return;
  stopping = true;
  for (const child of children) child.kill('SIGTERM');
  process.exitCode = code;
}

for (const signal of ['SIGTERM', 'SIGINT']) process.on(signal, () => stop());

function start(args, extraEnvironment = {}) {
  const child = spawn(python, args, {
    cwd: root, stdio: 'inherit', shell: false,
    env: { ...process.env, ...extraEnvironment },
  });
  children.push(child);
  child.on('error', (error) => { console.error(error.message); stop(1); });
  child.on('exit', (code) => { if (!stopping) stop(code || 1); });
  return child;
}

if (!existsSync(join(directory, 'index.html'))) {
  throw new Error('Build the isolated app with npm run test:e2e.');
}

// Check the test port first so an existing process cannot be mistaken for this test server.
await new Promise((resolve, reject) => {
  const probe = createServer();
  probe.once('error', (error) => reject(error.code === 'EADDRINUSE'
    ? new Error(`Port ${port} is already in use. Check http://127.0.0.1:${port}.`) : error));
  probe.listen(port, '127.0.0.1', () => probe.close(resolve));
});

// A fresh database for every test run; never point the browser tests at the development wallet.
start(['-m', 'uvicorn', 'api_fixture:create_app', '--factory', '--host', '127.0.0.1', '--port', String(port), '--no-proxy-headers'], {
  PYTHONPATH: [join(root, 'backend/tests'), join(root, 'backend/src')].join(':'), FUNDME_ENVIRONMENT: 'test', FUNDME_DEMO_ENABLED: 'true',
  FUNDME_DATABASE_PATH: join(databaseDirectory, 'wallet.sqlite3'),
  FUNDME_WEB_DIRECTORY: directory, FUNDME_DATABASE_NETWORK: 'public',
  FUNDME_ALLOWED_ORIGINS: `http://127.0.0.1:${port},http://localhost:${port}`,
  FUNDME_TEST_OTP: '246810', FUNDME_TERMII_API_KEY: '',
  FUNDME_EMAIL_PROVIDER: '', FUNDME_RESEND_API_KEY: '', FUNDME_EMAIL_FROM: '', FUNDME_SUPPORT_EMAIL: '',
  FUNDME_DATABASE_URL: '', FUNDME_PAYMENT_PROVIDER: '', FUNDME_AIRTIME_PROVIDER: '',
  FUNDME_PROVIDER_MODE: 'test', FUNDME_FLUTTERWAVE_SECRET_KEY: '',
  FUNDME_FLUTTERWAVE_WEBHOOK_SECRET: '', FUNDME_PUSH_ENABLED: 'false', FUNDME_EXPO_ACCESS_TOKEN: '',
  FUNDME_AUTH_SECRET: 'fundme-browser-tests-isolated-auth-secret',
});
