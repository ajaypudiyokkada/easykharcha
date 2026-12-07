import { useCallback } from 'react';

import { ApiError } from '../api/client';
import { useAuth } from '../auth/AuthContext';
import { formatSoldQty, formatTimeOnly } from '../format';
import { printSlip } from '../invoices/print';
import { strings } from '../strings';

const s = strings.orderBits;

export type OrderDetail = {
  id: number;
  label: string;
  order_type: 'dine_in' | 'takeaway' | 'delivery';
  status: string;
  invoice_id: number | null;
  invoice_number: string | null;
  slip_size?: '58' | '80';
  tokens: {
    id: number;
    display: string;
    status: string;
    is_addon: boolean;
    delivered: boolean;
    created_at: string;
    items: { name: string; quantity: string; note: string }[];
  }[];
};

/** Prints one token's kitchen slip with the browser's print dialog. Returns null when it printed
 * (or the dialog opened), or a plain sentence to show when it could not. */
export function useSlipPrinter(): (orderId: number, tokenId: number) => Promise<string | null> {
  const { authedFetch, businesses } = useAuth();
  const business = businesses[0];
  return useCallback(
    async (orderId: number, tokenId: number) => {
      if (!business) return s.slipFailed;
      try {
        const order = await authedFetch<OrderDetail>(
          `/businesses/${business.id}/orders/${orderId}/`,
        );
        const token = order.tokens.find((t) => t.id === tokenId);
        if (!token) return s.slipFailed;
        const printed = printSlip(
          {
            business: business.name,
            token: token.display,
            label: order.label,
            time: formatTimeOnly(token.created_at, business.timezone ?? 'Asia/Kolkata'),
            typeText: s.slip[order.order_type],
            addonText: token.is_addon ? s.slip.addon : null,
            items: token.items.map((item) => ({ ...item, quantity: formatSoldQty(item.quantity) })),
          },
          order.slip_size ?? '80',
        );
        return printed ? null : s.slipUnavailable;
      } catch (err) {
        return err instanceof ApiError && err.kind === 'server' && (err.status ?? 500) < 500
          ? err.message
          : s.slipFailed;
      }
    },
    [authedFetch, business],
  );
}
