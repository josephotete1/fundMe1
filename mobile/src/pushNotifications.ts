import { Platform } from 'react-native';
import Constants from 'expo-constants';
import type { FundMeApi } from './api';
import { strings as s } from './strings';

// Ask for device permission, obtain an Expo push token and register it with the signed-in account.
export async function enablePushNotifications(api: FundMeApi): Promise<void> {
  const config = await api.request<{ push_available: boolean }>('/config');
  const projectId = Constants.easConfig?.projectId ?? Constants.expoConfig?.extra?.eas?.projectId;
  if (Platform.OS !== 'android' || !projectId || !config.push_available) throw new Error(s.profile.pushUnavailable);
  const Notifications = await import('expo-notifications');
  await Notifications.setNotificationChannelAsync('account-updates', {
    name: s.profile.notifications, importance: Notifications.AndroidImportance.DEFAULT,
    lockscreenVisibility: Notifications.AndroidNotificationVisibility.PRIVATE,
  });
  const current = await Notifications.getPermissionsAsync();
  const permission = current.granted ? current : await Notifications.requestPermissionsAsync();
  if (!permission.granted) throw new Error(s.profile.pushDenied);
  const { data } = await Notifications.getExpoPushTokenAsync({ projectId });
  await api.request('/push/register', { method: 'POST', body: JSON.stringify({ token: data }) });
}

// Existing permission is enough to renew a token after sign-in or foregrounding.
// Only the explicit Enable control is allowed to prompt for a new permission.
// Listen for token changes while the session is active. The caller disposes the listener on cleanup.
export function watchPushRegistration(api: FundMeApi): () => void {
  const projectId = Constants.easConfig?.projectId ?? Constants.expoConfig?.extra?.eas?.projectId;
  if (Platform.OS !== 'android' || !projectId) return () => {};
  let active = true;
  let syncing = false;
  let subscription: { remove(): void } | undefined;
  void (async () => {
    const [config, preferences] = await Promise.all([
      api.request<{ push_available: boolean }>('/config'),
      api.request<{ notifications_enabled: boolean }>('/preferences'),
    ]);
    if (!active || !config.push_available || !preferences.notifications_enabled) return;
    const Notifications = await import('expo-notifications');
    if (!active || !(await Notifications.getPermissionsAsync()).granted) return;
    async function sync() {
      if (!active || syncing) return;
      syncing = true;
      try {
        const { data } = await Notifications.getExpoPushTokenAsync({ projectId });
        if (active) await api.request('/push/register', { method: 'POST', body: JSON.stringify({ token: data }) });
      } catch { /* Retry on the next authorized foreground session. */ }
      finally { syncing = false; }
    }
    if (!active) return;
    subscription = Notifications.addPushTokenListener(() => { void sync(); });
    await sync();
  })().catch(() => { /* Permission and connectivity errors remain available in Settings. */ });
  return () => { active = false; subscription?.remove(); };
}
