import { useEffect, useState } from 'react';

import type { InvoiceSettings } from '../api/invoices';
import { useAuth } from '../auth/AuthContext';

/** Last value read per business, so a screen that mounts again starts from it, not from "off". */
const lastKnown = new Map<string | number, boolean>();

/** Whether Guest tabs is switched on for this business (read through invoice-settings, which anyone
 * who can bill can read), and whether that has been read yet. `on` is false until known, and the
 * last value is kept if a read fails; a screen that redirects when tabs are off must wait for
 * `loaded` first, or a reload would bounce it away before the setting arrives. */
export function useGuestTabs(enabled = true): { on: boolean; loaded: boolean } {
  const { authedFetch, businesses } = useAuth();
  const businessId = businesses[0]?.id;
  const [state, setState] = useState(() => {
    const known = businessId !== undefined && enabled ? lastKnown.get(businessId) : undefined;
    return { on: known ?? false, loaded: known !== undefined };
  });
  useEffect(() => {
    if (!businessId || !enabled) {
      setState({ on: false, loaded: false });
      return;
    }
    const known = lastKnown.get(businessId);
    setState({ on: known ?? false, loaded: known !== undefined });
    authedFetch<InvoiceSettings>(`/businesses/${businessId}/invoice-settings/`)
      .then((row) => {
        const value = row.guest_tabs_enabled === true;
        lastKnown.set(businessId, value);
        setState({ on: value, loaded: true });
      })
      .catch(() => setState((current) => ({ ...current, loaded: true })));
  }, [authedFetch, businessId, enabled]);
  return state;
}

export function useGuestTabsOn(enabled = true): boolean {
  return useGuestTabs(enabled).on;
}
