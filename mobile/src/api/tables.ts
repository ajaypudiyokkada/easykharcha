export type DiningTable = {
  id: number;
  name: string;
  sort_order: number;
  is_active: boolean;
};

export type AddTablesResult = {
  added: number;
  skipped: number;
  tables: DiningTable[];
};
