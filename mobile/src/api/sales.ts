export type SaleSource = 'manual';

export type Sale = {
  id: number;
  sell_item: number;
  sell_item_name: string;
  business_date: string;
  quantity: string;
  amount: string;
  source: SaleSource;
  recorded_by: number;
  recorded_by_name: string;
  created_at: string;
};

export type SalesSummary = {
  sales_today: string;
  items_sold_today: string;
  last_update_at: string | null;
  last_7_days: string;
};

export type SaleListResponse = {
  count: number;
  next: string | null;
  previous: string | null;
  results: Sale[];
  summary: SalesSummary;
};

/** Step 93: one order on the Sales screen = an invoice, or one manual "Record sales" save. */
export type SaleOrder = {
  kind: 'invoice' | 'manual';
  /** Invoice id for an invoice; "m<first sale id>" for a manual entry. */
  id: number | string;
  label: string;
  time: string;
  document: 'tax_invoice' | 'bill_of_supply' | 'bill' | null;
  source: 'created' | 'imported' | null;
  payment_status: 'paid' | 'unpaid' | 'part_paid' | 'on_tab' | null;
  payment_mode: string | null;
  payment_proof_attached: boolean;
  /** Step P1: the payment lines of an invoice, and its tip. */
  payments?: { mode: string; amount: string; payer_name: string }[];
  tip_amount?: string;
  /** Step P2: what is still owed on this invoice. */
  balance_due?: string;
  total: string;
  items: { name: string; quantity: string; amount: string }[];
  /** Manual entries only: the rows a delete removes. */
  sale_ids: number[];
  /** Orders add-on: the order behind an invoice, or null. */
  order_id?: number | null;
  order_label?: string | null;
  tokens?: { id: number; display: string; status: string; delivered: boolean }[];
};

/** One line being drafted in the Record sales sheet, before it's sent to the server. */
export type SaleLineDraft = {
  sellItemId: number | null;
  quantity: string;
  amount: string;
};

/** Step 93: GET sales/day/ — one dish per row for the whole day, plus the orders it came from. */
export type SaleDayContribution = {
  order_kind: 'invoice' | 'manual';
  order_id: number | string;
  label: string;
  time: string;
  quantity: string;
  amount: string;
};

export type SaleDayItem = {
  sell_item_id: number;
  name: string;
  quantity: string;
  amount: string;
  orders_count: number;
  contributions: SaleDayContribution[];
};

export type SaleDay = {
  date: string;
  summary: {
    sales_total: string;
    items_sold: string;
    last_update: string | null;
    /** Invoices and manual entries behind the total, and the unpaid part (before tax). */
    invoices: number;
    manual_entries: number;
    unpaid_total: string;
    /** Step P1, from the payment lines: money received by mode (with tax), the cash kept in the
     * drawer, and tips (not revenue). */
    payments_by_mode?: Record<string, string>;
    /** Step P2: owed on every unvoided invoice. */
    dues_outstanding?: string;
    cash_kept?: string;
    tips_total?: string;
  };
  items: SaleDayItem[];
  orders: SaleOrder[];
};
