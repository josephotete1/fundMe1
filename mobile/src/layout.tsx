import type { ReactNode } from 'react';
import { Platform, View, useWindowDimensions } from 'react-native';

// Window width determines when the app gains the desktop sidebar and extra space for panels.
export function useLayout() {
  const { width } = useWindowDimensions();
  return { desktop: Platform.OS === 'web' && width >= 960, spacious: width >= 1280 };
}

/** Keep reading order and form state consistent as the window changes size. */
// Place the secondary panel beside the main content on desktop and below it on a phone.
export function Columns({ children, secondary, ratio = 1.5, testID }: {
  children: ReactNode; secondary: ReactNode; ratio?: number; testID?: string;
}) {
  const { desktop } = useLayout();
  return <View testID={testID} style={{ flexDirection: desktop ? 'row' : 'column', gap: desktop ? 24 : 20, alignItems: 'stretch' }}>
    <View style={{ flex: desktop ? ratio : undefined, minWidth: 0, gap: 20 }}>{children}</View>
    <View style={{ flex: desktop ? 1 : undefined, minWidth: 0, gap: 20 }}>{secondary}</View>
  </View>;
}
