import { useFocusEffect } from 'expo-router';
import { useCallback, useState } from 'react';

import type { RunningOrders } from '../api/orders';
import { useAuth } from '../auth/AuthContext';

/** The open (pay later) orders that are still running, refreshed whenever the screen is shown. It
 * only asks when Kitchen tokens are on, and a failed read simply means "none to show". */
export function useRunningOrders(enabled: boolean): RunningOrders | null {
  const { authedFetch, businesses } = useAuth();
  const businessId = businesses[0]?.id;
  const [data, setData] = useState<RunningOrders | null>(null);
  useFocusEffect(
    useCallback(() => {
      if (!enabled || !businessId) {
        setData(null);
        return;
      }
      authedFetch<RunningOrders>(`/businesses/${businessId}/orders/open/`)
        .then(setData)
        .catch(() => setData(null));
    }, [authedFetch, businessId, enabled]),
  );
  return data;
}
