import { currentLocale, strings as s } from './strings.ts';
import { useEffect, useRef, useState } from 'react';
import { AppState, Platform } from 'react-native';
import AsyncStorage from '@react-native-async-storage/async-storage';
import * as SecureStore from 'expo-secure-store';
import * as Crypto from 'expo-crypto';
import { ApiError, FundMeApi } from './api';
import { API_URL } from './environment';
import type { Account } from './types';
import { clearProtected, readProtected, writeProtected } from './protectedStorage';
import { snapshotStore } from './storage';
import { watchPushRegistration } from './pushNotifications';

export type AuthMode = 'register' | 'signin' | 'recover' | 'backup' | 'unlock';
export type AuthChannel = 'email' | 'sms';
export interface AuthOptions { channels: AuthChannel[]; default_channel: AuthChannel }
export interface CodeChallenge { challenge_id: string; expires_in: number; channel: AuthChannel; delivery: 'email' | 'sms' | 'terminal' | 'test' }

// Different API installations get different token storage keys on the same device.
const secureSessionKey = () => Crypto.digestStringAsync(Crypto.CryptoDigestAlgorithm.SHA256, API_URL)
  .then((digest) => `fundme.session.${digest}`);

export function useSession() {
  const profileKey = `fundme:profile:${API_URL}`;
  const token = useRef<string | null>(null);
  const device = useRef('');
  const [api] = useState(() => new FundMeApi(API_URL, { prefix: '/v1', token: () => token.current }));
  const [account, setAccount] = useState<Account | null>(null);
  const [authOptions, setAuthOptions] = useState<AuthOptions>({ channels: ['email'], default_channel: 'email' });
  const [loading, setLoading] = useState(true);
  const [unlocked, setUnlocked] = useState(false);
  const [recoveryCode, setRecoveryCode] = useState<string | null>(null);
  const [storageWarning, setStorageWarning] = useState<string | null>(null);

  useEffect(() => {
    if (account && unlocked) return watchPushRegistration(api);
  }, [api, account?.id, account?.device_id, unlocked]);

  useEffect(() => {
    let cancelled = false;
    // If the server rejects the session, close private screens and discard the cached profile.
    api.onUnauthorized = () => {
      if (!cancelled) {
        token.current = null; setAccount(null); setUnlocked(false);
        void clearProtected(profileKey).catch(() => {});
      }
    };
    void (async () => {
      const options = api.request<AuthOptions>('/auth/options')
        .then((value) => { if (!cancelled) setAuthOptions(value); })
        .catch(() => { /* Email remains the default; a retry reports any connection error. */ });
      try {
        device.current = Crypto.randomUUID();
        try {
          let id = await AsyncStorage.getItem('fundme:installation');
          if (!id) { id = device.current; await AsyncStorage.setItem('fundme:installation', id); }
          device.current = id;
        } catch { setStorageWarning(s.clientErrors.device); }
        if (Platform.OS !== 'web') token.current = await SecureStore.getItemAsync(await secureSessionKey());
        const profile = await api.request<Account>('/auth/me');
        if (!cancelled) setAccount(profile);
      } catch (error) {
        if (error instanceof ApiError && error.code === 'connection_error') {
          try {
            const raw = await readProtected(profileKey);
            const saved = raw ? JSON.parse(raw) as { account: Account; expires: number } : null;
            // Cached metadata can show the lock screen; unlocking still requires the server.
            if (!cancelled && saved && saved.expires > Date.now() && saved.account.id && saved.account.device_id) setAccount(saved.account);
          } catch { /* A missing or damaged cache never grants access. */ }
        }
      }
      finally { await options; if (!cancelled) setLoading(false); }
    })();
    const listener = AppState.addEventListener('change', (state) => { if (state !== 'active') setUnlocked(false); });
    return () => { cancelled = true; listener.remove(); api.onUnauthorized = undefined; };
  }, [api, profileKey]);

  async function requestCode(input: { phone: string; email: string; mode: Exclude<AuthMode, 'unlock'> }): Promise<CodeChallenge> {
    return api.request('/auth/request-code', { method: 'POST', body: JSON.stringify({ phone_number: input.phone,
      email: input.email, purpose: input.mode === 'backup' ? 'signin' : input.mode, locale: currentLocale() }) });
  }

  // A successful code challenge returns the account and can also return a one-time recovery code.
  async function verify(input: { challenge: string; code: string; pin: string; name: string; replaceDevice: boolean; recovery: string; remember: boolean; rotateRecovery: boolean }) {
    const result = await api.request<{ token: string; account: Account; recovery_code: string | null }>('/auth/verify-code', {
      method: 'POST', body: JSON.stringify({ challenge_id: input.challenge, code: input.code, pin: input.pin,
        name: input.name, device_id: device.current, device_name: Platform.OS === 'web' ? 'Web browser' : 'Android phone',
        replace_device: input.replaceDevice, recovery_code: input.recovery, remember_device: input.remember,
        rotate_recovery_code: input.rotateRecovery }),
    });
    token.current = result.token;
    setAccount(result.account);
    setRecoveryCode(result.recovery_code);
    setUnlocked(true);
    try {
      if (input.remember) await writeProtected(profileKey, JSON.stringify({ account: result.account, expires: Date.now() + 7 * 86400_000 }));
      else await clearProtected(profileKey);
    } catch { setStorageWarning(s.clientErrors.profile); }
    if (Platform.OS !== 'web') {
      try {
        if (input.remember) await SecureStore.setItemAsync(await secureSessionKey(), result.token);
        else await SecureStore.deleteItemAsync(await secureSessionKey());
      } catch { setStorageWarning(s.clientErrors.session); }
    }
  }

  async function unlock(pin: string) {
    const profile = await api.request<Account>('/auth/unlock', { method: 'POST', body: JSON.stringify({ pin }) });
    setAccount(profile);
    setUnlocked(true);
  }

  async function refreshAccount() {
    setAccount(await api.request<Account>('/auth/me'));
  }

  // Remove credentials and account-scoped copies of private data when the session ends.
  async function clearSession() {
    const current = account;
    token.current = null;
    setUnlocked(false);
    setAccount(null);
    setRecoveryCode(null);
    await clearProtected(profileKey);
    if (current) {
      const namespace = `${api.baseUrl}:${current.id}:${current.device_id}`;
      await snapshotStore(namespace).clear();
      await clearProtected(`fundme:timeline:${namespace}`);
    }
    if (Platform.OS !== 'web') await SecureStore.deleteItemAsync(await secureSessionKey());
  }

  async function logout() {
    await api.request('/auth/logout', { method: 'POST' });
    await clearSession();
  }

  async function revoke(deviceId: string, pin: string) {
    await api.request(`/auth/devices/${encodeURIComponent(deviceId)}/revoke`, { method: 'POST', body: JSON.stringify({ pin }) });
    if (deviceId === account?.device_id) await clearSession();
  }

  return { api, account, authOptions, loading, unlocked, recoveryCode, storageWarning, requestCode, verify, unlock, logout, revoke, refreshAccount,
    lock: () => setUnlocked(false),
    dismissRecovery: () => setRecoveryCode(null) };
}

export type Session = ReturnType<typeof useSession>;
