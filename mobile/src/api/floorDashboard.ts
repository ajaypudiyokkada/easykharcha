/** The floor dashboard (GET floor/dashboard/): areas with tables and their running orders. */

export type TableState = 'free' | 'ordering' | 'preparing' | 'ready' | 'served' | 'bill_printed';

export type DashToken = { id: number; display: string; state: 'preparing' | 'ready' | 'delivered' };

export type DashItem = {
  id: number;
  name: string;
  quantity: string;
  amount: string;
  token_display: string | null;
  state: 'preparing' | 'ready' | 'delivered' | null;
};

export type DashOrder = {
  id: number;
  label: string;
  order_type: 'dine_in' | 'takeaway' | 'delivery';
  table_id: number | null;
  opened_at: string;
  open_seconds: number;
  items_count: string;
  total: string;
  state: Exclude<TableState, 'free'>;
  bill_printed: boolean;
  tokens: DashToken[];
  items: DashItem[];
};

export type DashTable = {
  id: number;
  name: string;
  area: number | null;
  row: number;
  col: number;
  seats: number | null;
  shape: 'square' | 'round';
  state: TableState;
  orders: DashOrder[];
};

export type DashArea = { id: number; name: string; tables: DashTable[] };

export type FloorDashboard = {
  server_time: string;
  areas: DashArea[];
  counter: DashOrder[];
  summary: {
    tables_total: number;
    tables_busy: number;
    running_orders: number;
    running_total: string;
    ready_to_serve: number;
  };
};
