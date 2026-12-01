/** New order's light convenience memory, kept on this device per business: the last 6 table/name
 * labels and the last order type. Any storage failure just means "nothing remembered". Same platform
 * split as invoices/draft.ts (web localStorage, native SecureStore). */

import * as SecureStore from 'expo-secure-store';
import { Platform } from 'react-native';

export type OrderType = 'dine_in' | 'takeaway' | 'delivery';
export type OrderPrefs = { labels: string[]; type: OrderType };

const TYPES: OrderType[] = ['dine_in', 'takeaway', 'delivery'];
const MAX_LABELS = 6;
const DEFAULT: OrderPrefs = { labels: [], type: 'dine_in' };

function storageKey(businessId: number): string {
  return `easykharcha.order_prefs.${businessId}`;
}

async function read(key: string): Promise<string | null> {
  if (Platform.OS === 'web') {
    return typeof localStorage === 'undefined' ? null : localStorage.getItem(key);
  }
  return SecureStore.getItemAsync(key);
}

async function write(key: string, value: string): Promise<void> {
  if (Platform.OS === 'web') {
    if (typeof localStorage !== 'undefined') localStorage.setItem(key, value);
    return;
  }
  await SecureStore.setItemAsync(key, value);
}

export async function loadOrderPrefs(businessId: number): Promise<OrderPrefs> {
  try {
    const raw = await read(storageKey(businessId));
    if (!raw) return DEFAULT;
    const parsed = JSON.parse(raw) as Partial<OrderPrefs>;
    const labels = Array.isArray(parsed.labels)
      ? parsed.labels.filter((l): l is string => typeof l === 'string').slice(0, MAX_LABELS)
      : [];
    const type = TYPES.includes(parsed.type as OrderType) ? (parsed.type as OrderType) : 'dine_in';
    return { labels, type };
  } catch {
    return DEFAULT;
  }
}

/** Puts `label` first (no duplicates, case-insensitive), keeps 6, and remembers the type. */
export function rememberOrder(prefs: OrderPrefs, label: string, type: OrderType): OrderPrefs {
  const rest = prefs.labels.filter((l) => l.toLowerCase() !== label.toLowerCase());
  return { labels: [label, ...rest].slice(0, MAX_LABELS), type };
}

export async function saveOrderPrefs(businessId: number, prefs: OrderPrefs): Promise<void> {
  try {
    await write(storageKey(businessId), JSON.stringify(prefs));
  } catch {
    // Convenience only.
  }
}
