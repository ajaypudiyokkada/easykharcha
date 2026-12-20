/** The Floor badge's shared state (the number of orders ready to deliver) and the "An order is
 * ready" notice. Same shape and reasoning as kitchenStore.ts: module-level, because every screen
 * draws its own AppShell and a rise must be compared against what the previous screen saw. */

import { useSyncExternalStore } from 'react';

import { ApiError } from '../api/client';

type State = {
  /** null = not known yet (or the person has no floor access). */
  enabled: boolean | null;
  ready: number;
  /** Running orders (what the Floor screen lists): the nav badge. */
  running: number;
  noticeAt: number | null;
};

const NOTICE_MS = 6000;
let state: State = { enabled: null, ready: 0, running: 0, noticeAt: null };
let floorOpen = false;
let noticeTimer: ReturnType<typeof setTimeout> | null = null;
const listeners = new Set<() => void>();

function set(next: Partial<State>) {
  state = { ...state, ...next };
  listeners.forEach((l) => l());
}

export function subscribe(listener: () => void): () => void {
  listeners.add(listener);
  return () => listeners.delete(listener);
}

export function getState(): State {
  return state;
}

export function useFloorState(): State {
  return useSyncExternalStore(subscribe, getState, getState);
}

/** The Floor screen marks itself open so a ready order never shows the notice over it. */
export function setFloorOpen(open: boolean) {
  floorOpen = open;
  if (open && state.noticeAt !== null) set({ noticeAt: null });
}

export function dismissFloorNotice() {
  if (noticeTimer) clearTimeout(noticeTimer);
  set({ noticeAt: null });
}

/** The Floor screen's own fresh count, so the badge agrees at once. */
export function setReadyFromFloor(ready: number, running: number) {
  set({ enabled: true, ready, running });
}

export function resetFloor() {
  if (noticeTimer) clearTimeout(noticeTimer);
  floorOpen = false;
  set({ enabled: null, ready: 0, running: 0, noticeAt: null });
}

type Fetcher = <T>(path: string) => Promise<T>;

/** True once the server has said the add-on is off for this business — the poller stops asking. */
export function isFloorKnownOff(): boolean {
  return state.enabled === false;
}

/** One cheap read of GET floor/count/. A 403 means the add-on was switched off (or access removed),
 * so the entry disappears; any other failure keeps the last known state. */
export async function refreshFloorCount(businessId: number, fetcher: Fetcher): Promise<void> {
  try {
    const row = await fetcher<{ ready: number; running: number }>(
      `/businesses/${businessId}/floor/count/`,
    );
    const rose = state.enabled === true && row.ready > state.ready && !floorOpen;
    set({ enabled: true, ready: row.ready, running: row.running });
    if (rose) {
      if (noticeTimer) clearTimeout(noticeTimer);
      set({ noticeAt: Date.now() });
      noticeTimer = setTimeout(() => set({ noticeAt: null }), NOTICE_MS);
    }
  } catch (err) {
    if (err instanceof ApiError && (err.code === 'KITCHEN_OFF' || err.status === 403)) {
      set({ enabled: false, ready: 0, running: 0, noticeAt: null });
    }
  }
}
