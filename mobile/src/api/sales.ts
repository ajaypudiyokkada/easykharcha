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
  payment_status: 'paid' | 'unpaid' | null;
  payment_mode: string | null;
  payment_proof_attached: boolean;
  total: string;
  items: { name: string; quantity: string; amount: string }[];
  /** Manual entries only: the rows a delete removes. */
  sale_ids: number[];
};

/** One line being drafted in the Record sales sheet, before it's sent to the server. */
export type SaleLineDraft = {
  sellItemId: number | null;
  quantity: string;
  amount: string;
};
