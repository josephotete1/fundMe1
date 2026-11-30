import { AndroidConfig, withAndroidManifest } from '@expo/config-plugins';
import type { ConfigContext, ExpoConfig } from 'expo/config';

export default function configure({ config }: ConfigContext): ExpoConfig {
  // A release build needs an HTTPS API. The isolated device-test build has a separate Android package name.
  const production = process.env.EAS_BUILD_PROFILE === 'production';
  const nativeTest = process.env.FUNDME_NATIVE_TEST === 'true';
  const endpoint = process.env.EXPO_PUBLIC_API_URL;
  if (production && (!endpoint || new URL(endpoint).protocol !== 'https:')) {
    throw new Error('Set EXPO_PUBLIC_API_URL to the HTTPS service before building for production.');
  }
  if (production && nativeTest) throw new Error('Native test configuration cannot be used for a production build.');
  if (endpoint) {
    const url = new URL(endpoint);
    if (url.username || url.password) throw new Error('The public API URL must not contain credentials.');
  }
  const configured: ExpoConfig = {
    ...config, name: 'fundMe', slug: 'fundme',
    android: {
      ...config.android,
      package: nativeTest ? 'com.fundme.app.testing' : 'com.fundme.app',
      allowBackup: false,
      ...(process.env.FUNDME_GOOGLE_SERVICES_FILE ? { googleServicesFile: process.env.FUNDME_GOOGLE_SERVICES_FILE } : {}),
    },
    extra: {
      ...config.extra,
      ...(process.env.FUNDME_EAS_PROJECT_ID ? { eas: { projectId: process.env.FUNDME_EAS_PROJECT_ID } } : {}),
    },
    plugins: [...(config.plugins ?? []), ['expo-secure-store', { configureAndroidBackup: true }],
      ['expo-notifications', { defaultChannel: 'account-updates', color: '#4682B4' }]],
  };
  // Set the Android cleartext policy during native project generation for the selected build mode.
  return withAndroidManifest(configured, (result) => {
    const application = AndroidConfig.Manifest.getMainApplicationOrThrow(result.modResults);
    application.$['android:usesCleartextTraffic'] = nativeTest ? 'true' : 'false';
    return result;
  });
}
