export type KitchenOrderType = 'dine_in' | 'takeaway' | 'delivery';

export type KitchenToken = {
  id: number;
  display: string;
  order_id: number;
  order_label: string;
  order_type: KitchenOrderType;
  is_addon: boolean;
  /** The business day the token was made on (YYYY-MM-DD). */
  business_day?: string;
  status: string;
  items: { name: string; quantity: string; note: string }[];
  created_at: string;
  /** Seconds waited as of `server_time` (so a wrong device clock cannot mislead). */
  age_seconds: number;
  payment: 'paid' | 'unpaid';
};

export type KitchenBoard = {
  server_time: string;
  amber_minutes: number;
  red_minutes: number;
  tokens: KitchenToken[];
  /** Cancelled items the cook has not dismissed yet. */
  /** Still open from an earlier business day: kept off today's board. */
  earlier?: KitchenToken[];
  notices?: { id: number; text: string; detail?: string; created_at: string }[];
};

export type KitchenTokenState = {
  id: number;
  display: string;
  status: string;
  closed_at: string | null;
  closed_by_name: string | null;
  already_closed?: boolean;
};

export type ClosedTodayRow = {
  id: number;
  display: string;
  order_label: string;
  closed_at: string;
  minutes_taken: number;
  closed_by_name: string | null;
};

export type ClosedToday = {
  business_day: string;
  count: number;
  average_minutes: number | null;
  tokens: ClosedTodayRow[];
};
