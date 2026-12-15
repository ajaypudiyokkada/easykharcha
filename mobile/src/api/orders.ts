/** Open orders (pay later): the order detail, the running list and the cancel reasons. */

export type CancelReason = 'wrong_order' | 'changed_mind' | 'out_of_stock' | 'other';

export const CANCEL_REASONS: CancelReason[] = [
  'wrong_order',
  'changed_mind',
  'out_of_stock',
  'other',
];

export type OrderLine = {
  id: number;
  name: string;
  quantity: string;
  rate: string;
  amount: string;
  note: string;
  status: 'active' | 'cancelled';
  token_id: number | null;
  token_display: string | null;
  cancel_reason: string;
  cancelled_by_name: string | null;
  cancelled_at: string | null;
};

export type OrderToken = {
  id: number;
  display: string;
  status: 'open' | 'closed' | 'cancelled';
  is_addon: boolean;
  delivered: boolean;
  created_at: string;
};

export type OpenOrderDetail = {
  id: number;
  label: string;
  order_type: 'dine_in' | 'takeaway' | 'delivery';
  status: 'open' | 'closed' | 'cancelled';
  mode: 'open' | 'prepaid';
  invoice_id: number | null;
  invoice_number: string | null;
  opened_at: string;
  cancel_reason: string;
  running_total: string;
  items: OrderLine[];
  tokens: OrderToken[];
};

export type RunningOrder = {
  id: number;
  label: string;
  order_type: 'dine_in' | 'takeaway' | 'delivery';
  opened_at: string;
  open_seconds: number;
  items_count: string;
  total: string;
  tokens_in_kitchen: number;
};

export type RunningOrders = { orders: RunningOrder[]; total: string };

/** What "Send to kitchen" (a new open order or an add-on) answers. */
export type SentToKitchen = {
  order_id: number;
  order_label: string;
  token_id: number;
  token_display: string;
  token_business_day: string;
  order_total: string;
};
