import { spawn } from 'node:child_process';
import { existsSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { join } from 'node:path';

const root = fileURLToPath(new URL('../', import.meta.url));
const sdk = process.env.ANDROID_HOME || process.env.ANDROID_SDK_ROOT;
if (!sdk || !existsSync(join(sdk, 'platform-tools', 'adb'))) {
  throw new Error('Install the licensed Android SDK packages and set ANDROID_HOME first. See docs/android-release.md.');
}
// Build the testing package with its own API address so it can coexist with a normal installation.
const environment = {
  ...process.env, FUNDME_NATIVE_TEST: 'true', EXPO_NO_TELEMETRY: '1',
  EXPO_NO_DOTENV: '1', EAS_BUILD_PROFILE: 'native-test',
  EXPO_PUBLIC_API_URL: process.env.EXPO_PUBLIC_API_URL || 'http://10.0.2.2:18000',
};
async function run(command, args, cwd) {
  await new Promise((resolve, reject) => {
    const child = spawn(command, args, { cwd, env: environment, stdio: 'inherit', shell: false });
    child.once('error', reject);
    child.once('exit', (code) => code === 0 ? resolve() : reject(new Error(`Build step failed (${code}).`)));
  });
}
await run(process.execPath, ['node_modules/expo/bin/cli', 'prebuild', '--platform', 'android', '--no-install'], root);
// Gradle builds the app and its device tests after Expo generates the native project.
await run('./gradlew', ['assembleRelease', 'bundleRelease', ':fundme-device:assembleDebugAndroidTest',
  '--no-daemon', '--max-workers=2'], join(root, 'android'));
console.log('Test APK and AAB: mobile/android/app/build/outputs. These use com.fundme.app.testing and a development signing key.');
