export type TableShape = 'square' | 'round';

export type DiningTable = {
  id: number;
  name: string;
  sort_order: number;
  is_active: boolean;
  /** Floor layout: the area and the cell (from 0) in that area's grid. */
  area?: number | null;
  row?: number;
  col?: number;
  seats?: number | null;
  shape?: TableShape;
};

export type AddTablesResult = {
  added: number;
  skipped: number;
  tables: DiningTable[];
};

export type FloorArea = {
  id: number;
  name: string;
  sort_order: number;
  tables: DiningTable[];
};
