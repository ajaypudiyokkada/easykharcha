import { useEffect, useState } from 'react';

import type { InvoiceSettings } from '../api/invoices';
import { useAuth } from '../auth/AuthContext';

/** Step 93: whether this business's Owner requires a proof photo for non-cash payments. Off until
 * the setting loads; the server is the real judge either way, this only shapes the screen. */
export function useRequireProof(): boolean {
  const { authedFetch, businesses } = useAuth();
  const businessId = businesses[0]?.id;
  const [required, setRequired] = useState(false);
  useEffect(() => {
    if (!businessId) return;
    authedFetch<InvoiceSettings>(`/businesses/${businessId}/invoice-settings/`)
      .then((row) => setRequired(row.require_payment_proof === true))
      .catch(() => setRequired(false));
  }, [authedFetch, businessId]);
  return required;
}
