import { strings as s } from './strings.ts';
import { Platform } from 'react-native';
import AsyncStorage from '@react-native-async-storage/async-storage';
import * as SecureStore from 'expo-secure-store';
import { AESEncryptionKey, AESSealedData, aesDecryptAsync, aesEncryptAsync } from 'expo-crypto';

// The native cache key is protected by the OS keystore. The browser preview uses
// a non-extractable Web Crypto key in IndexedDB. Neither cache authorizes spending.
let nativeKey: Promise<AESEncryptionKey> | undefined;
let webKey: Promise<CryptoKey> | undefined;

// Android stores the encryption key separately from the encrypted records in AsyncStorage.
function nativeCacheKey(create: boolean): Promise<AESEncryptionKey> {
  if (!nativeKey) nativeKey = (async () => {
    const stored = await SecureStore.getItemAsync('fundme.cache.key.v1');
    if (stored) return AESEncryptionKey.import(stored, 'base64');
    if (!create) throw new Error(s.clientErrors.secureKey);
    const key = await AESEncryptionKey.generate();
    await SecureStore.setItemAsync('fundme.cache.key.v1', await key.encoded('base64'), {
      keychainAccessible: SecureStore.WHEN_UNLOCKED_THIS_DEVICE_ONLY,
    });
    return key;
  })().catch((error: unknown) => { nativeKey = undefined; throw error; });
  return nativeKey;
}

// IndexedDB retains a Web Crypto key across reloads so private cached records can be reopened.
function browserCacheKey(create: boolean): Promise<CryptoKey> {
  if (!webKey) webKey = (async () => {
    const database = await new Promise<IDBDatabase>((resolve, reject) => {
      const request = indexedDB.open('fundme-private-cache', 1);
      request.onupgradeneeded = () => request.result.createObjectStore('keys');
      request.onsuccess = () => resolve(request.result);
      request.onerror = () => reject(request.error);
      request.onblocked = () => reject(new Error(s.clientErrors.cacheBlocked));
    });
    try {
      const stored = await new Promise<CryptoKey | undefined>((resolve, reject) => {
        const request = database.transaction('keys', 'readonly').objectStore('keys').get('v1');
        request.onsuccess = () => resolve(request.result as CryptoKey | undefined);
        request.onerror = () => reject(request.error);
      });
      if (stored) return stored;
      if (!create) throw new Error(s.clientErrors.secureKey);
      const candidate = await crypto.subtle.generateKey({ name: 'AES-GCM', length: 256 }, false, ['encrypt', 'decrypt']);
      // Recheck in a write transaction: another tab may have generated a key.
      return await new Promise<CryptoKey>((resolve, reject) => {
        const transaction = database.transaction('keys', 'readwrite');
        const store = transaction.objectStore('keys');
        const request = store.get('v1');
        let selected = candidate;
        request.onsuccess = () => {
          if (request.result) selected = request.result as CryptoKey;
          else store.put(candidate, 'v1');
        };
        transaction.oncomplete = () => resolve(selected);
        transaction.onabort = () => reject(transaction.error ?? new Error(s.clientErrors.cacheOpen));
        transaction.onerror = () => reject(transaction.error);
      });
    } finally { database.close(); }
  })().catch((error: unknown) => { webKey = undefined; throw error; });
  return webKey;
}

function encode(bytes: Uint8Array): string {
  let binary = '';
  for (const byte of bytes) binary += String.fromCharCode(byte);
  return btoa(binary);
}
function decode(value: string): Uint8Array<ArrayBuffer> {
  return Uint8Array.from(atob(value), (char) => char.charCodeAt(0));
}

// Encrypt each value with its storage name as associated data to bind it to that location.
export async function writeProtected(key: string, value: string): Promise<void> {
  const plaintext = new TextEncoder().encode(value);
  const additionalData = new TextEncoder().encode(key);
  let sealed: string;
  if (Platform.OS === 'web') {
    const encryptionKey = await browserCacheKey(true);
    const iv = crypto.getRandomValues(new Uint8Array(12));
    const ciphertext = await crypto.subtle.encrypt({ name: 'AES-GCM', iv, additionalData }, encryptionKey, plaintext);
    const combined = new Uint8Array(iv.length + ciphertext.byteLength);
    combined.set(iv); combined.set(new Uint8Array(ciphertext), iv.length);
    sealed = encode(combined);
  } else {
    const encrypted = await aesEncryptAsync(plaintext, await nativeCacheKey(true), { additionalData });
    sealed = await encrypted.combined('base64');
  }
  await AsyncStorage.setItem(key, JSON.stringify({ version: 1, sealed }));
}

// Read the envelope version and decrypt using the same storage name that was used to write it.
export async function readProtected(key: string): Promise<string | null> {
  const raw = await AsyncStorage.getItem(key);
  if (!raw) return null;
  const envelope = JSON.parse(raw) as { version: number; sealed: string };
  if (envelope.version !== 1 || typeof envelope.sealed !== 'string') throw new Error(s.clientErrors.savedInvalid);
  const additionalData = new TextEncoder().encode(key);
  let plaintext: Uint8Array;
  if (Platform.OS === 'web') {
    const combined = decode(envelope.sealed);
    if (combined.length < 28) throw new Error(s.clientErrors.savedIncomplete);
    const decrypted = await crypto.subtle.decrypt({ name: 'AES-GCM', iv: combined.slice(0, 12), additionalData },
      await browserCacheKey(false), combined.slice(12));
    plaintext = new Uint8Array(decrypted);
  } else {
    plaintext = await aesDecryptAsync(AESSealedData.fromCombined(envelope.sealed), await nativeCacheKey(false), { additionalData });
  }
  return new TextDecoder().decode(plaintext);
}

export async function clearProtected(key: string): Promise<void> { await AsyncStorage.removeItem(key); }
