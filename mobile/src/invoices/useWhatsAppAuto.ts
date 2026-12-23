import { useEffect, useState } from 'react';

import type { InvoiceSettings } from '../api/invoices';
import { useAuth } from '../auth/AuthContext';

/** Whether bills go out on WhatsApp automatically for this business (read through invoice-settings,
 * which anyone who can bill can read). False until known. */
export function useWhatsAppAuto(): boolean {
  const { authedFetch, businesses } = useAuth();
  const businessId = businesses[0]?.id;
  const [on, setOn] = useState(false);
  useEffect(() => {
    if (!businessId) return;
    authedFetch<InvoiceSettings>(`/businesses/${businessId}/invoice-settings/`)
      .then((row) => setOn(row.whatsapp_auto_bills === true))
      .catch(() => undefined);
  }, [authedFetch, businessId]);
  return on;
}
