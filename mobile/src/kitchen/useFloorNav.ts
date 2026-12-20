import { useEffect } from 'react';

import { useAuth } from '../auth/AuthContext';
import { can } from '../auth/permissions';
import { isFloorKnownOff, refreshFloorCount, resetFloor, useFloorState } from './floorStore';
import { useAppVisible } from './useAppVisible';

const POLL_MS = 10000;

/** What AppShell needs for the Floor entry: whether to show it, the ready count and the moment of
 * the last "An order is ready" notice. Only people with floor.view call the server; the count
 * endpoint doubles as the "is the add-on on" check. Polls every 10 seconds while visible. */
export function useFloorNav(): {
  show: boolean;
  ready: number;
  running: number;
  noticeAt: number | null;
} {
  const { businesses, authedFetch } = useAuth();
  const business = businesses[0];
  const hasAccess = can(business?.permissions ?? [], 'floor.view');
  const visible = useAppVisible();
  const state = useFloorState();
  const businessId = business?.id;

  useEffect(() => {
    if (!businessId || !hasAccess) {
      resetFloor();
      return;
    }
    if (!visible) return;
    void refreshFloorCount(businessId, authedFetch);
    // Once the server says the add-on is off, stop asking (it answers 403 every time). Opening
    // another screen starts this effect again, so switching it on is picked up on the next page.
    const timer = setInterval(() => {
      if (isFloorKnownOff()) {
        clearInterval(timer);
        return;
      }
      void refreshFloorCount(businessId, authedFetch);
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [businessId, hasAccess, visible, authedFetch]);

  return {
    show: hasAccess && state.enabled === true,
    ready: state.ready,
    running: state.running,
    noticeAt: state.noticeAt,
  };
}
