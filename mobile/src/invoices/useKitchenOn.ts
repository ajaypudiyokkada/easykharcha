import { useEffect, useState } from 'react';

import type { InvoiceSettings } from '../api/invoices';
import { useAuth } from '../auth/AuthContext';

/** Whether this business has Kitchen tokens on (read through invoice-settings, which a Manager can
 * read too). False until it loads, and on any failure: the New order entry then simply isn't shown. */
export function useKitchenOn(): boolean {
  const { authedFetch, businesses } = useAuth();
  const businessId = businesses[0]?.id;
  const [on, setOn] = useState(false);
  useEffect(() => {
    if (!businessId) return;
    authedFetch<InvoiceSettings>(`/businesses/${businessId}/invoice-settings/`)
      .then((row) => setOn(row.kitchen_tokens_enabled === true))
      .catch(() => setOn(false));
  }, [authedFetch, businessId]);
  return on;
}
