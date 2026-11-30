import { createContext, useContext } from 'react';
import type { ThemeName } from './types';

// Shared brand colors keep the welcome screen, balance card and checkout actions consistent.
export const brand = {
  navy: '#102F4B', steel: '#4682B4', sky: '#87CEEB', ice: '#F0F8FF',
  onNavy: '#F5FAFF', onNavyMuted: '#C6DFF1',
  balanceGradient: ['#102F4B', '#1D4C71', '#396F98'] as const,
  welcomeGradient: ['#0E2844', '#173C59', '#295B7E'] as const,
  actionGradient: ['#326F9C', '#22557C'] as const,
};

// Screens request colors by purpose, so changing the theme updates text, borders and surfaces together.
export const palettes = {
  light: {
    background: brand.ice, surface: '#FFFFFF', elevated: '#E7F1F9',
    text: '#142D43', muted: '#4E6579', border: '#C9DBE8',
    primary: '#295F89', primarySoft: '#DDEDF8', onPrimary: '#FFFFFF',
    promo: '#DCEEF9', promoText: '#143851', promoMuted: '#3C5F76',
    success: '#007A3F', successSoft: '#DDF8E8', warning: '#946012', warningSoft: '#FFF5DF',
    danger: '#BE2D48', dangerSoft: '#FFE8ED', hero: brand.navy,
  },
  dark: {
    background: '#0B1B2A', surface: '#12283A', elevated: '#1C354B',
    text: '#F0F8FF', muted: '#B4C9DA', border: '#334E64',
    primary: '#9FD6F2', primarySoft: '#1E405B', onPrimary: '#0C2D44',
    promo: '#23465F', promoText: '#EDF7FF', promoMuted: '#C3DFF0',
    success: '#68E8A3', successSoft: '#123B29', warning: '#F1C784', warningSoft: '#3C3120',
    danger: '#FFA1AF', dangerSoft: '#402430', hero: brand.navy,
  },
};

export interface ThemeContextValue {
  name: ThemeName;
  colors: typeof palettes.light;
  setTheme: (name: ThemeName) => void;
}

export const ThemeContext = createContext<ThemeContextValue>({
  name: 'light', colors: palettes.light, setTheme: () => {},
});

export function useTheme() { return useContext(ThemeContext); }

// These names match the bundled Inter files loaded when App starts.
export const font = {
  regular: 'Inter_400Regular', medium: 'Inter_500Medium',
  semibold: 'Inter_600SemiBold', bold: 'Inter_700Bold', extra: 'Inter_800ExtraBold',
};
