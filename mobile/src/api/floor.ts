export type FloorTokenStatus = 'preparing' | 'ready' | 'delivered';

export type FloorToken = {
  id: number;
  display: string;
  status: FloorTokenStatus;
  ready_since: string | null;
  delivered_at: string | null;
  delivered_by_name: string | null;
};

export type FloorOrder = {
  id: number;
  label: string;
  order_type: 'dine_in' | 'takeaway' | 'delivery';
  mode: string;
  total: string;
  invoice_id: number | null;
  invoice_number: string | null;
  created_at: string;
  group: 'ready' | 'preparing' | 'delivered';
  tokens: FloorToken[];
};

export type FloorResponse = {
  server_time: string;
  orders: FloorOrder[];
};

export type FloorTokenState = {
  id: number;
  display: string;
  status: FloorTokenStatus;
  delivered_at: string | null;
  delivered_by_name: string | null;
  already_delivered?: boolean;
};
