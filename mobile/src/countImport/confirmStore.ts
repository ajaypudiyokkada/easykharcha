/** The confirm step of one stock-count import, kept on the device (web `localStorage`, native
 * `SecureStore`): the idempotency key is made ONCE per import draft and reused by every retry, so a
 * save that half-worked (the network dropped after the server saved) can never make a second count.
 * Also the count date and type the owner chose, so a reload comes back to the same step. Any storage
 * failure just means "nothing saved". */

import * as SecureStore from 'expo-secure-store';
import { Platform } from 'react-native';

import { newIdempotencyKey } from '../invoices/draft';

export type ConfirmProgress = {
  /** Idempotency key for the confirm call of THIS import. */
  key: string;
  date: string | null;
  type: 'opening' | 'closing' | null;
};

const storageKey = (importId: number) => `easykharcha.count_confirm.${importId}`;

async function getItem(key: string): Promise<string | null> {
  if (Platform.OS === 'web') {
    return typeof localStorage === 'undefined' ? null : localStorage.getItem(key);
  }
  return SecureStore.getItemAsync(key);
}

async function setItem(key: string, value: string): Promise<void> {
  if (Platform.OS === 'web') {
    if (typeof localStorage !== 'undefined') localStorage.setItem(key, value);
    return;
  }
  await SecureStore.setItemAsync(key, value);
}

export const confirmStorage = {
  /** The saved progress, or a fresh one (with a new key) that is saved straight away. */
  async loadOrCreate(importId: number): Promise<ConfirmProgress> {
    try {
      const raw = await getItem(storageKey(importId));
      if (raw) {
        const p = JSON.parse(raw) as ConfirmProgress;
        if (typeof p?.key === 'string' && p.key) {
          return {
            key: p.key,
            date: typeof p.date === 'string' ? p.date : null,
            type: p.type === 'opening' || p.type === 'closing' ? p.type : null,
          };
        }
      }
    } catch {
      // Fall through to a fresh one.
    }
    const fresh: ConfirmProgress = { key: newIdempotencyKey(), date: null, type: null };
    await confirmStorage.save(importId, fresh);
    return fresh;
  },
  async save(importId: number, progress: ConfirmProgress): Promise<void> {
    try {
      await setItem(storageKey(importId), JSON.stringify(progress));
    } catch {
      // Best effort only.
    }
  },
  async clear(importId: number): Promise<void> {
    try {
      if (Platform.OS === 'web') {
        if (typeof localStorage !== 'undefined') localStorage.removeItem(storageKey(importId));
      } else {
        await SecureStore.deleteItemAsync(storageKey(importId));
      }
    } catch {
      // Best effort only.
    }
  },
};

/** Row errors from a refused confirm, handed to the review screen so it can mark those lines. Held in
 * memory only: they are about this moment, not worth keeping on the device. */
let pendingRowErrors: Record<string, string> = {};

// A refusal that belongs to the whole sheet (no line id) is kept under this key.
export const SHEET_ERROR = '_sheet';

export const rowErrorStore = {
  set(errors: Record<string, string>) {
    pendingRowErrors = errors;
  },
  take(): Record<string, string> {
    const out = pendingRowErrors;
    pendingRowErrors = {};
    return out;
  },
};
