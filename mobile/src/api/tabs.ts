export type TabGuest = {
  id: number;
  name: string;
  mobile: string;
  room_ref: string;
};

export type TabRow = {
  id: number;
  number: string;
  status: 'open' | 'closed';
  guest: TabGuest;
  bill_count: number;
  oldest_bill_date: string | null;
  billed: string;
  paid: string;
  balance: string;
  opened_at: string;
};

export type TabList = { count: number; balance: string; results: TabRow[] };

export type TabInvoice = {
  id: number;
  number: string;
  sale_date: string;
  total: string;
  balance: string;
  payment_status: 'paid' | 'unpaid' | 'part_paid' | 'on_tab';
};

export type TabPaymentRow = {
  id: number;
  amount: string;
  mode: string;
  reference: string;
  created_at: string;
  received_by: string;
  proof_available: boolean;
};

export type TabDetail = TabRow & {
  invoices: TabInvoice[];
  payments: TabPaymentRow[];
  payment_id?: number;
};

export type OpenTabGuest = TabGuest & { tab_number: string; balance: string };

/** The `tab` of a bill: an existing guest, or a new one (name required). */
export type TabSpec =
  { guest_id: number } | { guest: { name: string; mobile: string; room_ref: string } };
