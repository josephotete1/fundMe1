import { createContext, useContext } from 'react';

// The workspace publishes its lock state so private views can hide sensitive content immediately.
export const PrivacyContext = createContext(true);
export function usePrivateViewVisible() { return useContext(PrivacyContext); }
