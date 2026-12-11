import { useEffect, useState } from 'react';

import type { InvoiceSettings } from '../api/invoices';
import { useAuth } from '../auth/AuthContext';

/** The last value read for each business, kept for the life of the app so a screen that mounts
 * again (every page change remounts the side menu) starts from it instead of from "off". */
const lastKnown = new Map<string | number, boolean>();

/** Whether this business has Kitchen tokens on (read through invoice-settings, which a Manager can
 * read too). While it loads, and if the read fails, the last known value is kept; it is false only
 * for a business never read yet. `enabled` false skips the server call (for someone who cannot
 * place orders anyway). */
export function useKitchenOn(enabled = true): boolean {
  const { authedFetch, businesses } = useAuth();
  const businessId = businesses[0]?.id;
  const [on, setOn] = useState(() =>
    businessId !== undefined && enabled ? (lastKnown.get(businessId) ?? false) : false,
  );
  useEffect(() => {
    if (!businessId || !enabled) {
      setOn(false);
      return;
    }
    setOn(lastKnown.get(businessId) ?? false);
    authedFetch<InvoiceSettings>(`/businesses/${businessId}/invoice-settings/`)
      .then((row) => {
        const value = row.kitchen_tokens_enabled === true;
        lastKnown.set(businessId, value);
        setOn(value);
      })
      .catch(() => undefined);
  }, [authedFetch, businessId, enabled]);
  return on;
}
