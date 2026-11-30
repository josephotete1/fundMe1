# Android validation and release

Version 0.3.0 uses Expo 58 / React Native 0.88 and a local Kotlin module for device-key confirmation. Native prebuild and Expo module discovery succeeded. No APK/AAB has been compiled, no native test has run, and no production signing or store release has been performed.

Google's [Android SDK License](https://developer.android.com/studio/terms) requires acceptance before installing build packages. Approval is still pending in this workspace. JDK 21 and Android command-line tools were downloaded under `/tmp`; platforms/build-tools and an emulator/device are not configured.

## Build configuration

`app.json` declares version 0.3.0 / Android version code 3. Production package identity is `com.fundme.app`; test builds use `com.fundme.app.testing`. Android backups are disabled, contact write permission is blocked, and cleartext traffic is disabled except for explicit native test builds.

`app.config.ts` rejects credential-bearing API URLs, requires HTTPS for the EAS production profile, and rejects combining that profile with native test mode. The custom module cannot run inside stock Expo Go.

| EAS profile | Artifact | Purpose |
| --- | --- | --- |
| `native-test` | APK | Disposable local backend, fixed test OTP, separate package ID |
| `preview` | Internal APK | Device acceptance against a configured HTTPS backend |
| `production` | AAB | Production build with version-code increment |

## Local test APK and AAB

Install JDK 21 and the Android SDK packages required by the generated Expo project after accepting the license. Configure `JAVA_HOME` and `ANDROID_HOME`; use a writable Gradle cache when the environment restricts the normal home directory.

From `mobile/`:

```sh
npm ci
EXPO_PUBLIC_API_URL=http://10.0.2.2:18000 npm run build:android:test
```

The script performs prebuild, `assembleRelease`, `bundleRelease` and compiles the module's Android instrumentation tests. It does not install SDK packages or accept licenses. Test outputs are:

- `android/app/build/outputs/apk/release/app-release.apk`
- `android/app/build/outputs/bundle/release/app-release.aab`

These use the test package ID and Expo's development signing key even though the Gradle variant is called release. They are not production-signed artifacts. Generated native directories and signing files are ignored by Git.

For an interactive development build, set the same test variables and run `npm run android`. The emulator uses `10.0.2.2` to reach the host. A physical device needs a reachable trusted-network API address; bind the isolated backend appropriately.

## Test backend and Maestro

Use a fresh disposable database. From the repository root:

```sh
PYTHONPATH=backend/tests:backend/src FUNDME_ENVIRONMENT=test FUNDME_DEMO_ENABLED=true FUNDME_TEST_OTP=246810 FUNDME_DATABASE_URL= FUNDME_DATABASE_PATH=/tmp/fundme-native-test.sqlite3 FUNDME_TERMII_API_KEY= FUNDME_EMAIL_PROVIDER= FUNDME_RESEND_API_KEY= FUNDME_EMAIL_FROM= FUNDME_PAYMENT_PROVIDER= FUNDME_AIRTIME_PROVIDER= FUNDME_PROVIDER_MODE=test FUNDME_PUSH_ENABLED=false venv/bin/python -m uvicorn api_fixture:create_app --factory --host 0.0.0.0 --port 18000
```

The fixed OTP and local funds belong only to this test fixture. Choose a new database filename on each fresh registration run. Install the test APK and use Maestro 2.0.10:

```sh
adb install android/app/build/outputs/apk/release/app-release.apk
maestro test --format junit --output native-results.xml .maestro/registration-and-recharge.yaml
```

The flow registers an account, saves its recovery acknowledgement, confirms a batch with the PIN, resolves a local outcome, opens its receipt, locks/unlocks after backgrounding, and revokes the device. It clears application state. The [Android workflow](../.github/workflows/android.yml) prepares APK/AAB artifacts and runs this flow on an emulator; that workflow has not been executed for these workspace changes.

## Device-key integration

The production module creates a non-exportable P-256 Android Keystore key, requires strong biometrics for each signature through a CryptoObject, and invalidates the key when biometric enrollment changes. The server enrolls its public key after checking the PIN, issues a challenge bound to account/device/session/batch, and verifies the signature before issuing a single-use payment confirmation.

The server verifies possession of the enrolled key. It does not validate Android hardware attestation or Play Integrity. Offline biometric unlocking is not implemented; PIN unlock requires the server.

On an Android device with screen lock and strong biometrics enrolled, run:

```sh
cd android
./gradlew :fundme-device:connectedDebugAndroidTest
```

The instrumentation test invokes the same key-generation code as the Expo bridge, checks that the private key cannot be exported, and verifies that signing without biometric authorization is rejected. A positive prompt/signature flow, cancellation, biometric enrollment changes, session replacement and revocation still need device acceptance against the API.

## Push configuration

Set `FUNDME_EAS_PROJECT_ID` to the actual Expo project UUID and `FUNDME_GOOGLE_SERVICES_FILE` to the private Android Firebase configuration path. Configure FCM credentials in EAS. On the server, enable push and provide the private Expo access token; production requires it. Never add that server token to the mobile environment.

The explicit Settings control requests permission and registers the token for the authorized device. Existing permission permits renewal after sign-in/unlock and token changes. The worker tracks Expo tickets/receipts, retries delivery and revokes dead tokens. Actual notification delivery has not been tested on a phone.

## Production signing and release

Choose the final application identity, signing ownership, HTTPS service and EAS project. With the EAS CLI and account configured:

```sh
eas build --platform android --profile preview
eas build --platform android --profile production
```

Set `EXPO_PUBLIC_API_URL` and the project/file environment values in the selected EAS build environment. Keep the upload keystore and passwords in the approved credential store. These commands create builds; they do not submit to Play Console. `npm run export:android` only generates JavaScript/assets and is not an APK/AAB build.

Record build ID, source revision, dependency lockfile, version code and signing certificate. Verify the APK signature with the installed build-tools' `apksigner verify --verbose --print-certs`; verify the AAB upload signature before Play submission. Promote a tested build through internal testing before public rollout, and retain rollback artifacts.

## Device and accessibility acceptance

Record Android version/model, screen size, font scaling and build identity. Exercise contact permission approval/denial, contact-picker return, background locking and retained drafts, PIN keyboard entry, biometric prompt acceptance/cancellation/key invalidation, expired/revoked sessions, interrupted purchases, resumed pending outcomes, receipts/sharing, clipboard, checkout return, push permission/delivery, language and dark mode.

Review TalkBack labels/focus, keyboard and switch access, touch targets, large text, small screens, contrast and status announcements. Browser Axe checks do not replace these native checks. Before release, complete provider and deployment acceptance, privacy policy and data-safety disclosures, store screenshots/support details, and the incident/rollback plan in [operations](operations.md).
