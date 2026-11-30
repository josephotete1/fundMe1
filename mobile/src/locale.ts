import AsyncStorage from '@react-native-async-storage/async-storage';
import { useSyncExternalStore } from 'react';
import { currentLocale, setLocale, subscribeLocale, type Locale } from './strings';

// Subscribe React to the catalog shared by screens and by non-React helpers such as money formatting.
export function useLocale() { return useSyncExternalStore(subscribeLocale, currentLocale, () => 'en-NG' as Locale); }
export async function loadLocale() {
  try {
    const saved = await AsyncStorage.getItem('fundme:locale');
    if (saved === 'en-NG' || saved === 'fr-NG') setLocale(saved);
  } catch { /* English remains available if preference storage is unavailable. */ }
}
// Apply the selected language and store the preference for the next launch.
export async function saveLocale(locale: Locale) {
  setLocale(locale);
  await AsyncStorage.setItem('fundme:locale', locale);
}
