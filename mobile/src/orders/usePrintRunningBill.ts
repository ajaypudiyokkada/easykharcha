import { useCallback } from 'react';

import type { InvoiceSettings } from '../api/invoices';
import { useAuth } from '../auth/AuthContext';
import { printReceipt, ROLL_COLUMNS } from '../invoices/print';
import { strings } from '../strings';
import { buildRunningBillLines, type RunningBillOrder } from './runningBill';

/** Prints an open order's running bill (what is ordered so far) and marks it "Bill printed" on the
 * Floor. Resolves to null when it printed, or a sentence to show when it could not. The order stays
 * open either way. */
export function usePrintRunningBill(): (
  orderId: number,
  order: RunningBillOrder,
) => Promise<string | null> {
  const { authedFetch, businesses } = useAuth();
  const business = businesses[0];
  return useCallback(
    async (orderId, order) => {
      if (!business) return strings.openOrder.printFailed;
      let header: string[] = [];
      let size: '58' | '80' = '80';
      try {
        const row = await authedFetch<InvoiceSettings>(
          `/businesses/${business.id}/invoice-settings/`,
        );
        header = [row.bill_address, row.bill_phone].map((t) => (t ?? '').trim()).filter(Boolean);
        if (row.bill_print_size === '58') size = '58';
      } catch {
        // No bill settings for this person: the business name alone is enough for a running bill.
      }
      const lines = buildRunningBillLines(
        business.name,
        header,
        order,
        business.timezone ?? 'Asia/Kolkata',
        ROLL_COLUMNS[size],
      );
      if (!printReceipt(lines, size)) return strings.openOrder.printFailed;
      authedFetch(`/businesses/${business.id}/orders/${orderId}/bill-printed/`, {
        method: 'POST',
      }).catch(() => {});
      return null;
    },
    [authedFetch, business],
  );
}
