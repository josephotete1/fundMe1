import { spawn } from 'node:child_process';

// Forward interrupt signals to the child so cancelling the tests also stops the build or browser runner.
function run(args, environment = {}) {
  return new Promise((resolve, reject) => {
    const child = spawn(process.execPath, args, {
      stdio: 'inherit', shell: false, env: { ...process.env, ...environment },
    });
    let stopped;
    const interrupt = () => { stopped = 130; child.kill('SIGINT'); };
    const terminate = () => { stopped = 143; child.kill('SIGTERM'); };
    process.on('SIGINT', interrupt);
    process.on('SIGTERM', terminate);
    const cleanup = () => {
      process.off('SIGINT', interrupt);
      process.off('SIGTERM', terminate);
    };
    child.once('error', (error) => { cleanup(); reject(error); });
    child.once('exit', (code) => {
      cleanup();
      resolve(stopped ?? code ?? 1);
    });
  });
}

// Exercise the actual hosted layout: the exported app and API share one origin.
// Ignore local .env files and any inherited API override in the isolated bundle.
const exported = await run([
  'node_modules/expo/bin/cli', 'export', '--platform', 'web',
  '--output-dir', 'dist/e2e', '--max-workers', '2',
], {
  EXPO_PUBLIC_API_URL: '', EXPO_NO_DOTENV: '1',
  EXPO_OFFLINE: '1', EXPO_NO_TELEMETRY: '1', CI: '1',
});
process.exitCode = exported || await run(['node_modules/@playwright/test/cli.js', 'test', ...process.argv.slice(2)]);
