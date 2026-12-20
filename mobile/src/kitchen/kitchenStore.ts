/** The Kitchen badge's shared state: the open-token count, whether the add-on is on for this
 * business, and the "new kitchen order" notice. Module-level (not per screen) because every screen
 * draws its own AppShell: the count must survive navigation, and a rise must be compared against the
 * count the previous screen saw. */

import { Platform } from 'react-native';
import { useSyncExternalStore } from 'react';

import { ApiError } from '../api/client';
import { strings } from '../strings';

type State = {
  /** null = not known yet (or the person has no kitchen access). */
  enabled: boolean | null;
  count: number;
  /** When the count last went up while the board was not open; cleared after NOTICE_MS. */
  noticeAt: number | null;
};

const NOTICE_MS = 6000;
let state: State = { enabled: null, count: 0, noticeAt: null };
let boardOpen = false;
let quietUntil = 0;
let noticeTimer: ReturnType<typeof setTimeout> | null = null;
const listeners = new Set<() => void>();
let baseTitle: string | null = null;

function set(next: Partial<State>) {
  state = { ...state, ...next };
  applyTitle();
  listeners.forEach((l) => l());
}

function applyTitle() {
  if (Platform.OS !== 'web' || typeof document === 'undefined') return;
  if (baseTitle === null) baseTitle = document.title.replace(/^\(\d+\+?\)\s*/, '') || 'EasyKharcha';
  document.title = state.enabled && state.count > 0 ? `(${state.count}) ${baseTitle}` : baseTitle;
}

export function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function getState(): State {
  return state;
}

export function useKitchenState(): State {
  return useSyncExternalStore(subscribe, getState, getState);
}

/** The board marks itself open so a new token never shows the "New kitchen order" notice over it. */
export function setBoardOpen(open: boolean) {
  boardOpen = open;
  if (open && state.noticeAt !== null) set({ noticeAt: null });
}

export function dismissNotice() {
  if (noticeTimer) clearTimeout(noticeTimer);
  set({ noticeAt: null });
}

/** The person who just sent an order does not need "New kitchen order" about it: no notice for a
 * little while (a bit longer than one poll). */
export function quietKitchenNotice(ms = 20000) {
  quietUntil = Date.now() + ms;
}

/** Called by the board with its own fresh count so the badge agrees at once. */
export function setCountFromBoard(count: number) {
  set({ enabled: true, count });
}

/** Forget everything (no access, or signed out). */
export function resetKitchen() {
  if (noticeTimer) clearTimeout(noticeTimer);
  boardOpen = false;
  set({ enabled: null, count: 0, noticeAt: null });
}

type Fetcher = <T>(path: string) => Promise<T>;

/** True once the server has said Kitchen is off for this business — the poller stops asking. */
export function isKitchenKnownOff(): boolean {
  return state.enabled === false;
}

/** One cheap read of GET kitchen/count/. A KITCHEN_OFF answer means the switch was turned off, so the
 * entry disappears; any other failure (offline, server) keeps the last known state. */
export async function refreshKitchenCount(businessId: number, fetcher: Fetcher): Promise<void> {
  try {
    const row = await fetcher<{ open: number }>(`/businesses/${businessId}/kitchen/count/`);
    const rose =
      state.enabled === true && row.open > state.count && !boardOpen && Date.now() >= quietUntil;
    set({ enabled: true, count: row.open });
    if (rose) {
      if (noticeTimer) clearTimeout(noticeTimer);
      set({ noticeAt: Date.now() });
      noticeTimer = setTimeout(() => set({ noticeAt: null }), NOTICE_MS);
    }
  } catch (err) {
    if (err instanceof ApiError && (err.code === 'KITCHEN_OFF' || err.status === 403)) {
      set({ enabled: false, count: 0, noticeAt: null });
    }
  }
}

/** "9+" above 9. */
export function badgeText(count: number): string {
  return count > 9 ? strings.kitchen.badgeMany : String(count);
}
