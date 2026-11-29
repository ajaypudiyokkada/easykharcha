/** Which stock-count import is in flight, kept on the device (web `localStorage`, native
 * `SecureStore`) so a page reload — common when a phone camera takes over — resumes instead of
 * starting again. Same split and try/catch as `invoices/importStore.ts`; any storage failure just
 * means "nothing saved". */

import * as SecureStore from 'expo-secure-store';
import { Platform } from 'react-native';

function storageKey(businessId: number): string {
  return `easykharcha.count_import.${businessId}`;
}

export const countImportStorage = {
  async load(businessId: number): Promise<number | null> {
    try {
      const key = storageKey(businessId);
      const raw =
        Platform.OS === 'web'
          ? typeof localStorage === 'undefined'
            ? null
            : localStorage.getItem(key)
          : await SecureStore.getItemAsync(key);
      const id = raw ? Number(raw) : NaN;
      return Number.isInteger(id) ? id : null;
    } catch {
      return null;
    }
  },
  async save(businessId: number, importId: number): Promise<void> {
    try {
      const key = storageKey(businessId);
      if (Platform.OS === 'web') {
        if (typeof localStorage !== 'undefined') localStorage.setItem(key, String(importId));
      } else {
        await SecureStore.setItemAsync(key, String(importId));
      }
    } catch {
      // Best effort only.
    }
  },
  async clear(businessId: number): Promise<void> {
    try {
      const key = storageKey(businessId);
      if (Platform.OS === 'web') {
        if (typeof localStorage !== 'undefined') localStorage.removeItem(key);
      } else {
        await SecureStore.deleteItemAsync(key);
      }
    } catch {
      // Best effort only.
    }
  },
};
