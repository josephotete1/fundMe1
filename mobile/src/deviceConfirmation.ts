import { Platform } from 'react-native';
import { requireOptionalNativeModule } from 'expo-modules-core';
import type { FundMeApi } from './api';
import { strings as s } from './strings';
import type { Account, Recipient } from './types';

interface DeviceModule {
  isAvailable(): Promise<boolean>;
  createKey(deviceId: string): Promise<string>;
  deleteKey(deviceId: string): Promise<void>;
  sign(deviceId: string, payload: string, title: string, cancelLabel: string): Promise<string>;
}

const native = Platform.OS === 'android' ? requireOptionalNativeModule<DeviceModule>('FundMeDevice') : null;

export async function deviceBiometricsAvailable(): Promise<boolean> {
  try { return native ? await native.isAvailable() : false; } catch { return false; }
}

// Android creates the signing key. The backend records its public part after PIN confirmation.
export async function enrollDeviceBiometrics(api: FundMeApi, account: Account, pin: string): Promise<void> {
  if (!native) throw new Error(s.profile.biometricHint);
  const publicKey = await native.createKey(account.device_id);
  try {
    await api.request('/auth/biometrics/enroll', { method: 'POST', body: JSON.stringify({ pin, public_key: publicKey }) });
  } catch (error) {
    await native.deleteKey(account.device_id);
    throw error;
  }
}

export async function revokeDeviceBiometrics(api: FundMeApi, account: Account, pin: string): Promise<void> {
  await api.request('/auth/biometrics/revoke', { method: 'POST', body: JSON.stringify({ pin }) });
  await native?.deleteKey(account.device_id);
}

// Sign the server's challenge for these exact recipients, then exchange that signature for purchase approval.
export async function confirmWithBiometrics(api: FundMeApi, account: Account, key: string, recipients: Recipient[]): Promise<string> {
  if (!native) throw new Error(s.profile.biometricHint);
  const challenge = await api.request<{ challenge_id: string; payload: string }>('/auth/biometrics/challenge', {
    method: 'POST', body: JSON.stringify({ idempotency_key: key, recipients }),
  });
  const signature = await native.sign(account.device_id, challenge.payload, s.review.biometricPrompt, s.common.cancel);
  const result = await api.request<{ confirmation_token: string }>('/auth/biometrics/confirm', {
    method: 'POST', body: JSON.stringify({ challenge_id: challenge.challenge_id, signature, idempotency_key: key, recipients }),
  });
  return result.confirmation_token;
}
