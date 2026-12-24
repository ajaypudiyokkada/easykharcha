export type CountType = 'opening' | 'closing';
export type CountLineState = 'counted' | 'skipped' | 'not_sure';

/** What counts/form/ returns — id, name, unit and the unit-conversion fields QuantityInput needs,
 * for every role. No last count, no expected, no prices, no usual values: the server enforces the
 * blind rule by simply never selecting them. */
export type CountFormItem = {
  id: number;
  name: string;
  unit: string;
  unit_family: string;
  pack_size_base_qty: string | null;
  /** What a pack is called (crate, box, ...). */
  pack_name?: string;
  /** The stock category; blank = ungrouped. */
  group?: string;
  /** The last counted quantity in the stock unit; only sent to people who can review counts. */
  last_qty?: string | null;
  /** What the form starts this row at: the previous count's value minus the wastage since, in the
   * stock unit. null when the item was never counted (the row starts blank). */
  prefill_qty?: string | null;
  /** The wastage taken off since that count. */
  prefill_wastage?: string | null;
  /** C1: counted every day, or only on the weekly count day / the full list. */
  count_frequency?: 'daily' | 'weekly';
  /** C2: the shelf it is kept on (id into CountForm.areas); null = not set. */
  storage_area_id?: number | null;
  /** C3: what happened to it since the count this form starts from; null = same as before. */
  moved?: { sold_plates: string; bought: string; wasted: string; reason: string } | null;
  prefill_source?: {
    count_id: number;
    count_type: CountType;
    submitted_at: string;
    counted_by_name: string;
  } | null;
};

/** The count a form started from. A draft made from a different source count is stale. */
export type CountPrefill = {
  source_count_id: number | null;
  source_type: CountType | null;
  source_at: string | null;
  source_by: string;
};

export type CountFormArea = { id: number; name: string; order: number };

/** C1: which list the form opens on and how big each is. */
export type CountListInfo = {
  /** The owner's choice: every item in every count, or a short daily list. */
  mode: 'full' | 'short';
  weekly_day: boolean;
  default: 'daily' | 'full';
  daily_count: number;
  full_count: number;
  weekly_day_label: string;
  daily_minutes: number;
  full_minutes: number;
};

export type CountForm = {
  items: CountFormItem[];
  prefill: CountPrefill | null;
  areas: CountFormArea[];
  list: CountListInfo;
};

export type StockCount = {
  id: number;
  count_type: CountType | 'spot';
  business_date: string;
  counted_by: number;
  counted_by_name: string;
  submitted_at: string;
  deadline_at: string;
  is_late: boolean;
  minutes_late: number;
  missing_opening: boolean;
};

export type CountListEntry = StockCount & {
  items_counted: number;
  items_skipped: number;
  items_not_sure: number;
  /** Step 14, Owner/Manager only. */
  flagged_gaps: number;
};

export type GapStatus = 'ok' | 'not_comparable';

export type GapReasonCode =
  'no_previous_count' | 'not_sold' | 'recipe_not_confirmed' | 'sales_missing';

/** Why a line's gap can't be computed — `count`/`sell_items` for recipe_not_confirmed (how many,
 * and which, dishes on this item still need their recipe confirmed), `dates` for sales_missing (the
 * exact business dates in the window with no sale recorded at all). */
export type GapReason = {
  code: GapReasonCode;
  count?: number;
  sell_items?: { id: number; name: string }[];
  dates?: string[];
};

export type CountDetailLine = {
  id: number;
  stock_item: number;
  stock_item_name: string;
  unit: string;
  state: CountLineState;
  counted_qty: string | null;
  confirmed_unusual: boolean;
  previous_counted_qty: string | null;
  quantity_bought_since: string | null;
  quantity_wasted_since: string | null;
  used_since_last_count: string | null;
  /** Left at its pre-filled value: not recounted. */
  not_recounted?: boolean;
  /** Sales say it was used, but the count did not move. */
  used_but_unchanged?: boolean;
  /** Step 14, Owner/Manager only — the server omits none of these for Helper/Head chef, since they
   * can never reach this endpoint (no counts.review permission) in the first place. */
  expected_used: string | null;
  gap_qty: string | null;
  gap_value: string | null;
  gap_status: GapStatus;
  gap_reason: GapReason | null;
  flagged: boolean;
  /** U1b-3b-3: every quantity above, rolled onto one shared display unit (kg/L once any of them
   * is big enough) — base values above are kept untouched for anything still doing its own maths. */
  display_unit: string;
  display_counted_qty: string | null;
  display_previous_counted_qty: string | null;
  display_quantity_bought_since: string | null;
  display_quantity_wasted_since: string | null;
  display_used_since_last_count: string | null;
  display_expected_used: string | null;
  display_gap_qty: string | null;
};

export type PhotoState = 'none' | 'available' | 'removed';

export type CountDetail = StockCount & {
  /** Step SC-8: where the count came from and what is known about its sheet. */
  source?: 'manual' | 'imported';
  partly_saved?: boolean;
  photo_state?: PhotoState;
  items_not_counted?: { stock_item: number; name: string }[];
  lines: CountDetailLine[];
};

/** One row of `counts/history/` (every date, newest first). */
export type CountHistoryEntry = {
  id: number;
  count_type: CountType;
  business_date: string;
  source: 'manual' | 'imported';
  partly_saved: boolean;
  items_counted: number;
  items_skipped: number;
  has_photo: boolean;
  photo_removed: boolean;
};

/** What `POST .../confirm/` returns (the count plus the import's totals). */
export type ConfirmedCount = StockCount & {
  import_id: number;
  new_items_created: number;
  items_counted: number;
  sheet_lines_skipped: number;
};

/** One line as composed on the device before it's sent — counted_qty stays a string (the typed
 * value) until the moment of submit. */
export type CountLineDraft = {
  stockItem: CountFormItem;
  state: CountLineState;
  countedQty: string;
};

export type OpeningCountState = 'due' | 'late' | 'done' | 'skipped';
export type ClosingCountState = 'locked' | 'due' | 'late' | 'done';
export type NextCountAction = 'opening' | 'closing' | 'none';

/** Step 23b: one opening count, then one closing count, per business date, clearly guided. Shared
 * shape returned by both `counts/today/` (the Count screen's own, focused call) and `today/`
 * (Home's richer call, which adds wastage/team/alerts fields around the same opening/closing). */
export type TodayStatus = {
  business_date: string;
  /** Step 23d: true until the business has ever submitted a count — gates the Count screen's
   * "Starting stock" framing and Home's first-count nudge. */
  is_first_count: boolean;
  opening: {
    state: OpeningCountState;
    due_by: string;
    /** The owner chose "Skip opening today". */
    skipped?: boolean;
    done_at: string | null;
    by: string | null;
    /** Today's count, for "Fix a number" (the owner or whoever did it). */
    count_id?: number | null;
    by_id?: number | null;
  };
  closing: {
    state: ClosingCountState;
    due_from: string;
    done_at: string | null;
    by: string | null;
    count_id?: number | null;
    by_id?: number | null;
    /** True once a closing done now would be recorded without an opening for the day (the
     * opening was missed, not just skipped early) — lets the Count screen show the note before
     * saving, not just after. */
    missing_opening: boolean;
  };
  next_action: NextCountAction;
  wastage_entries_today: number;
  /** Owner/Manager (wastage.view_value) only: the money value of today's wastage. */
  wastage_value_today?: string;
  /** Only present for a role with counts.status (Head chef) — how many of the business's active
   * items have been counted by anyone today, out of how many there are. */
  team_progress?: { counted: number; total: number };
  /** Step 15, Owner/Manager only — the same count GET alerts/ would show. */
  alerts_count?: number;
};

/** `counts/today/`'s own response — same opening/closing/next_action, none of Home's extra
 * fields. */
export type CountsTodayStatus = Pick<
  TodayStatus,
  'business_date' | 'is_first_count' | 'opening' | 'closing' | 'next_action'
>;

/** C4: a spot check that is due now. Blind: no starting value, no last count. */
export type SpotCheckItem = {
  id: number;
  name: string;
  unit: string;
  unit_family: string;
  pack_size_base_qty: string | null;
  pack_name?: string;
  area: string;
};

export type SpotCheck = {
  id: number;
  number: number;
  expires_at: string;
  items: SpotCheckItem[];
};

export type SpotCheckResponse = { enabled: boolean; check: SpotCheck | null };

/** One row of the Reports "Spot checks" list. */
export type SpotRow = {
  count_id: number;
  stock_item: number;
  name: string;
  unit: string;
  counted: string;
  expected: string | null;
  difference: string | null;
  big: boolean;
  by: string;
  at: string;
};
