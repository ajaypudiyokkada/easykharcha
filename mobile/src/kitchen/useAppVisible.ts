import { useEffect, useState } from 'react';
import { AppState, Platform } from 'react-native';

/** True while the app is in front: the browser tab is visible (web) or the app is active (native).
 * The Kitchen board and the badge stop polling while this is false. */
export function useAppVisible(): boolean {
  const [visible, setVisible] = useState(isVisibleNow);
  useEffect(() => {
    if (Platform.OS === 'web') {
      if (typeof document === 'undefined') return;
      const onChange = () => setVisible(document.visibilityState !== 'hidden');
      document.addEventListener('visibilitychange', onChange);
      return () => document.removeEventListener('visibilitychange', onChange);
    }
    const sub = AppState.addEventListener('change', (state) => setVisible(state === 'active'));
    return () => sub.remove();
  }, []);
  return visible;
}

export function isVisibleNow(): boolean {
  if (Platform.OS === 'web') {
    return typeof document === 'undefined' || document.visibilityState !== 'hidden';
  }
  return AppState.currentState === 'active';
}
