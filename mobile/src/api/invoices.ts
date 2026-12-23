export type InvoiceLineKind = 'item' | 'not_item' | 'skipped';

export type InvoiceLine = {
  id: number;
  kind: InvoiceLineKind;
  name_as_printed: string;
  recorded_amount: string | null;
  sell_item: number | null;
  name: string;
  quantity: string | null;
  rate: string | null;
  amount: string | null;
  sale: number | null;
  gst_rate?: string | null;
  sac_code?: string;
};

export type PaymentModeKey = 'cash' | 'upi' | 'card' | 'bank_transfer';

export type Invoice = {
  id: number;
  number: string;
  source: 'created' | 'imported';
  status: 'posted' | 'void';
  sale_date: string;
  date_is_old: boolean;
  customer_name: string;
  customer_phone: string;
  subtotal: string;
  tax_rate: string;
  tax_amount: string;
  total: string;
  /** Step 90: set for GST documents; a customer bill (or an older invoice) has no snapshot. */
  document_type?: 'customer_bill' | 'tax_invoice' | 'bill_of_supply';
  gst_number?: string;
  seller_name?: string;
  seller_gstin?: string;
  seller_state_code?: string;
  seller_address?: string;
  tax_summary?: { rate: string; taxable: string; cgst: string; sgst: string }[];
  legal_note?: string;
  created_at: string;
  voided_at: string | null;
  void_reason: string;
  payment_status: 'paid' | 'unpaid' | 'part_paid' | 'on_tab';
  /** Guest tabs: the tab this bill sits on, and when it was settled through it. */
  tab_info?: {
    id: number;
    number: string;
    guest_name: string;
    room_ref: string;
    settled_on: string | null;
  } | null;
  /** Step P2: what is paid so far and what is still owed (0 for a void invoice). */
  paid_total?: string;
  balance_due?: string;
  /** The one mode, "split" when the lines differ, "" when unpaid (derived from the lines). */
  payment_mode: PaymentModeKey | 'split' | '';
  /** Step P1: how it was paid, one entry per payment line. */
  payments?: InvoicePaymentLine[];
  /** A tip: never part of the total, the tax or the printed bill. */
  tip_amount?: string;
  tip_mode?: PaymentModeKey | '';
  paid_at: string | null;
  proof_available: boolean;
  proof_removed: boolean;
  proof_already_used: boolean;
  bill_number_printed: string;
  bill_date_printed: string;
  bill_date: string | null;
  partly_recorded: boolean;
  lines_recorded: number;
  lines_total: number;
  printed_items_total: string | null;
  discount_total: string;
  tax_lines: { label: string; amount: string | null }[];
  round_off: string | null;
  bill_photo_available: boolean;
  bill_photo_removed: boolean;
  /** Orders add-on: the order behind this invoice, or null. */
  order_id?: number | null;
  order_label?: string | null;
  tokens?: InvoiceToken[];
  /** The automatic WhatsApp bill: '' when none was asked for. */
  wa_status?: '' | 'queued' | 'sent' | 'delivered' | 'read' | 'failed';
  wa_error?: string;
  lines: InvoiceLine[];
};

export type InvoicePaymentLine = {
  id: number;
  mode: PaymentModeKey;
  amount: string;
  cash_received: string | null;
  change_given: string;
  payer_name: string;
  created_at?: string;
  proof_available: boolean;
};

export type InvoiceToken = {
  id: number;
  display: string;
  status: string;
  delivered: boolean;
  delivered_at: string | null;
};

export type InvoiceSettings = {
  invoice_tax_enabled: boolean;
  invoice_tax_rate: string;
  bill_address: string;
  bill_phone: string;
  bill_gstin: string;
  require_payment_proof?: boolean;
  /** Read-only here; changed in Orders & Kitchen settings. */
  kitchen_tokens_enabled?: boolean;
  guest_tabs_enabled?: boolean;
  /** Bills go out on WhatsApp by themselves when a phone number is given. */
  whatsapp_auto_bills?: boolean;
  show_token_on_bill?: boolean;
  /** Open orders: the switch, and how a new order starts (prepaid, open or ask). */
  open_orders_enabled?: boolean;
  default_order_mode?: 'prepaid' | 'open' | 'ask';
  /** Step F3: print sizes (changed in Settings, Printing). */
  kitchen_slip_size?: '58' | '80';
  bill_print_size?: '58' | '80' | 'a5' | 'a4';
  auto_print_token?: boolean;
  gst_enabled: boolean;
  gst_registered_name: string;
  gst_state_code: string;
  gst_composition: boolean;
  gst_specified_premises: boolean;
  gst_mode?: 'off' | 'tax_invoice' | 'bill_of_supply';
  gst_food_rate?: string | null;
  composition_note?: string;
  seller?: { name: string; gstin: string; state_code: string; address: string };
};
