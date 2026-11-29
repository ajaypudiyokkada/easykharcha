// Step SC-7: the review of a read count sheet — the server's evaluation of the draft, and the
// owner's choices that are sent back to it. The client never works these states out itself.

export type StockMatch = {
  status: 'matched' | 'check_match' | 'new_item' | 'unmatched';
  how: string | null;
  stock_item_id: number | null;
  stock_item_name: string | null;
  score: number | null;
  alternatives: { stock_item_id: number; name: string; score?: number }[];
  variant_differs?: boolean;
  /** Whether "Remember this match" starts ticked (close matches only). */
  remember_default?: boolean;
};

export type SuggestedNewItem = {
  name: string;
  unit: string | null;
  low_stock_category: string;
  can_add: boolean;
  message?: string;
};

export type UnitState =
  'ok' | 'needs_quantity' | 'needs_pack_size' | 'unit_mismatch' | 'missing_unit' | null;

export type ReviewLine = {
  line_id: string;
  name_as_written: string;
  name_english?: string;
  /** Set when the owner corrected the name (the reading is then that name). */
  name_edited?: boolean;
  quantity: number | null;
  unit_as_written: string;
  section?: string | null;
  match: StockMatch;
  suggested_new_item: SuggestedNewItem | null;
  decision: 'item' | 'new_item' | 'skip' | 'uncounted' | null;
  resolved_stock_item_id: number | null;
  flags: string[];
  unit_state: UnitState;
  base_quantity?: string;
  message?: string;
  unit_suggestion?: string;
  listed_twice_with?: string[];
  new_item?: { name: string; unit: string; category: string | null };
};

export type SheetCheck = {
  code: string;
  severity: 'block' | 'warn' | 'info';
  data: Record<string, unknown>;
};

export type ReviewSummary = {
  lines_read: number;
  matched: number;
  to_check: number;
  new: number;
  needs_quantity: number;
  skipped: number;
  not_on_sheet: { count: number; first_names: string[] };
};

export type Evaluation = {
  count_date: string | null;
  count_type: string;
  lines: ReviewLine[];
  summary: ReviewSummary;
  checks: SheetCheck[];
  blocked: boolean;
};

/** The owner's choice for one line, kept on the client (and the device) until the confirm step. */
export type LineChoice = {
  decision?: 'item' | 'new_item' | 'skip';
  stockItemId?: number;
  newItem?: { name: string; unit: string; category: string | null };
  /** The name the owner corrected, used for matching and for a new item's name. */
  name?: string;
  /** Typed text, kept as typed; sent only when it is a number. */
  quantity?: string;
  unit?: string;
  packSize?: string;
  packRemember?: boolean;
  updatePackSize?: boolean;
  confirmUnusual?: boolean;
  remember?: boolean;
};

export type ListedTwiceMode = 'add_together' | 'keep_last';

export type ReviewState = {
  choices: Record<string, LineChoice>;
  listedTwice: Record<string, ListedTwiceMode>;
};
