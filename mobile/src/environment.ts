import { Platform } from 'react-native';

// A development build must reach the computer running the API. On Android's emulator its address is 10.0.2.2.
const host = Platform.OS === 'android' ? '10.0.2.2'
  : Platform.OS === 'web' && typeof window !== 'undefined' ? window.location.hostname : 'localhost';
// A hosted web export shares its HTTPS origin with the API. Development Expo
// still uses port 8000, and native releases require an explicit API URL.
const defaultUrl = Platform.OS === 'web' && typeof window !== 'undefined' && process.env.NODE_ENV === 'production'
  ? window.location.origin : `http://${host}:8000`;
export const API_URL = (process.env.EXPO_PUBLIC_API_URL || defaultUrl).replace(/\/+$/, '');
