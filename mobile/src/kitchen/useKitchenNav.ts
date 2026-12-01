import { useEffect } from 'react';

import { useAuth } from '../auth/AuthContext';
import { can } from '../auth/permissions';
import { refreshKitchenCount, resetKitchen, useKitchenState } from './kitchenStore';
import { useAppVisible } from './useAppVisible';

const POLL_MS = 10000;

/** What AppShell needs for the Kitchen entry: whether to show it, the open-token count, and the
 * moment of the last "new kitchen order" notice. Only people with kitchen.use ever call the server;
 * the count endpoint doubles as the "is Kitchen on for this business" check (403 KITCHEN_OFF).
 * Polls every 10 seconds while the app is visible, and once at once whenever a screen opens. */
export function useKitchenNav(): { show: boolean; count: number; noticeAt: number | null } {
  const { businesses, authedFetch } = useAuth();
  const business = businesses[0];
  const hasAccess = can(business?.permissions ?? [], 'kitchen.use');
  const visible = useAppVisible();
  const state = useKitchenState();
  const businessId = business?.id;

  useEffect(() => {
    if (!businessId || !hasAccess) {
      resetKitchen();
      return;
    }
    if (!visible) return;
    void refreshKitchenCount(businessId, authedFetch);
    const timer = setInterval(() => void refreshKitchenCount(businessId, authedFetch), POLL_MS);
    return () => clearInterval(timer);
  }, [businessId, hasAccess, visible, authedFetch]);

  return {
    show: hasAccess && state.enabled === true,
    count: state.count,
    noticeAt: state.noticeAt,
  };
}
