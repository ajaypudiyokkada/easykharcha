/** First-use help on the tap-to-add screen, remembered on this device (not per business). The tip
 * banner shows until it is closed or any tile has been tapped 3 times in total; the "Added 1" toast
 * shows once, on the very first tap. Any storage failure just means "nothing remembered" (the tip
 * may show again, never an error). Same platform split as orders/prefs.ts. */

import { useCallback, useEffect, useRef, useState } from 'react';
import * as SecureStore from 'expo-secure-store';
import { Platform } from 'react-native';

const KEY = 'easykharcha.tap_hint';
export const TIP_TAPS = 3;

type Saved = { closed: boolean; taps: number; toastShown: boolean };
const FRESH: Saved = { closed: false, taps: 0, toastShown: false };

async function read(): Promise<string | null> {
  if (Platform.OS === 'web') {
    return typeof localStorage === 'undefined' ? null : localStorage.getItem(KEY);
  }
  return SecureStore.getItemAsync(KEY);
}

async function write(value: string): Promise<void> {
  if (Platform.OS === 'web') {
    if (typeof localStorage !== 'undefined') localStorage.setItem(KEY, value);
    return;
  }
  await SecureStore.setItemAsync(KEY, value);
}

async function load(): Promise<Saved> {
  try {
    const raw = await read();
    if (!raw) return FRESH;
    const parsed = JSON.parse(raw) as Partial<Saved>;
    return {
      closed: parsed.closed === true,
      taps: typeof parsed.taps === 'number' ? parsed.taps : 0,
      toastShown: parsed.toastShown === true,
    };
  } catch {
    return FRESH;
  }
}

async function save(next: Saved): Promise<void> {
  try {
    await write(JSON.stringify(next));
  } catch {
    // nothing remembered; fine
  }
}

/** `tipVisible` is false until the saved state has loaded, so the banner never flashes. `toast` is
 * the message to show right now (null otherwise); `onTap` is called once per tile tap. */
export function useTapHint(toastText: string) {
  const [state, setState] = useState<Saved | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const latest = useRef<Saved | null>(null);

  useEffect(() => {
    load().then((loaded) => {
      latest.current = loaded;
      setState(loaded);
    });
  }, []);

  useEffect(() => {
    if (!toast) return;
    const timer = setTimeout(() => setToast(null), 3500);
    return () => clearTimeout(timer);
  }, [toast]);

  const update = useCallback((next: Saved) => {
    latest.current = next;
    setState(next);
    void save(next);
  }, []);

  const onTap = useCallback(() => {
    const current = latest.current ?? FRESH;
    const showToast = !current.toastShown;
    update({ ...current, taps: current.taps + 1, toastShown: true });
    if (showToast) setToast(toastText);
  }, [toastText, update]);

  const close = useCallback(() => {
    update({ ...(latest.current ?? FRESH), closed: true });
  }, [update]);

  return {
    tipVisible: state !== null && !state.closed && state.taps < TIP_TAPS,
    close,
    onTap,
    toast,
  };
}
