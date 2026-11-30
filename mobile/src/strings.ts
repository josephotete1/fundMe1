import { english } from './locales/en-NG.ts';
import { french } from './locales/fr-NG.ts';

export type Locale = 'en-NG' | 'fr-NG';
export const locales = { 'en-NG': english, 'fr-NG': french };
export let strings = english;
const listeners = new Set<() => void>();

export function currentLocale(): Locale { return strings.locale as Locale; }
// Replace the active catalog and notify the React components subscribed to language changes.
export function setLocale(locale: Locale): void {
  strings = locales[locale];
  for (const listener of listeners) listener();
}
export function subscribeLocale(listener: () => void): () => void {
  listeners.add(listener);
  return () => { listeners.delete(listener); };
}
