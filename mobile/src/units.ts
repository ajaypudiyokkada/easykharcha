/**
 * Step U1b-3a: the one shared unit module for every quantity-entry/display screen (purchases,
 * counts, wastage, dish ingredients, stock items) — promoted from the ingredient-only
 * `forms/unitConversion.ts`. Must match `backend/stock/units.py` exactly; `scripts/
 * check_units_parity.mjs` fails the build if the two tables drift apart. Deliberately has no
 * imports of its own (plain data + pure functions only) so that parity script can transpile and
 * evaluate this one file in isolation, same as the backend module depends on nothing app-state-ish.
 */

export const UnitFamily = {
  WEIGHT: 'weight',
  VOLUME: 'volume',
  COUNT: 'count',
} as const;

export type UnitFamilyValue = (typeof UnitFamily)[keyof typeof UnitFamily];

// Mirrors backend/stock/units.py's UNIT_FAMILY. `kg`/`L`/`tonne` are entry-only aliases — a stock
// item's own stored unit is never one of them once U1b-1's migration has run.
export const UNIT_FAMILY: Record<string, UnitFamilyValue> = {
  kg: UnitFamily.WEIGHT,
  g: UnitFamily.WEIGHT,
  tonne: UnitFamily.WEIGHT,
  L: UnitFamily.VOLUME,
  ml: UnitFamily.VOLUME,
};

export const BASE_UNIT_FOR_FAMILY: Record<string, string> = {
  [UnitFamily.WEIGHT]: 'g',
  [UnitFamily.VOLUME]: 'ml',
};

const UNIT_PLURALS: Record<string, string> = {
  piece: 'pieces',
  box: 'boxes',
  can: 'cans',
  bottle: 'bottles',
  packet: 'packets',
  crate: 'crates',
  case: 'cases',
  carton: 'cartons',
  pack: 'packs',
  tray: 'trays',
  bag: 'bags',
  tin: 'tins',
};

/** "can" -> "cans", "box" -> "boxes"; weight/volume labels (kg, g, L, ml) stay as they are. */
export function pluralUnit(unit: string): string {
  return UNIT_PLURALS[unit] ?? unit;
}

const UNIT_SINGULARS: Record<string, string> = Object.fromEntries(
  Object.entries(UNIT_PLURALS).map(([one, many]) => [many, one]),
);

/** The unit as it reads next to a number: "1 piece", "2 pieces", "1 can", "48 cans". Accepts the
 * singular or plural form; kg, g, L and ml never change. */
export function unitFor(unit: string, quantity: number): string {
  return quantity === 1 ? (UNIT_SINGULARS[unit] ?? unit) : pluralUnit(UNIT_SINGULARS[unit] ?? unit);
}

export function unitFamily(unit: string): UnitFamilyValue {
  return UNIT_FAMILY[unit] ?? UnitFamily.COUNT;
}

export function baseUnitFor(unit: string): string {
  const family = unitFamily(unit);
  return BASE_UNIT_FOR_FAMILY[family] ?? unit;
}

// Step U1b-2 (backend): generic "packaged" entry-unit labels, only meaningful for a weight/volume
// item that has set `pack_size_base_qty` — never applied to a count-family item.
// Step 77: `tray` joins, and a COUNT item with a pack size takes them too (30 eggs per tray) — except
// Setup UX step 2: a bottle item takes packs too (1 crate = 24 bottles), and crate/case/carton/pack join.
export const PACK_ENTRY_UNITS = new Set([
  'packet',
  'bag',
  'tin',
  'bottle',
  'box',
  'tray',
  'crate',
  'case',
  'carton',
  'pack',
]);

/** The names an owner can give an item's pack. */
export const PACK_NAMES = ['crate', 'box', 'case', 'carton', 'pack'] as const;
export type PackName = (typeof PACK_NAMES)[number];

// Step 77: fixed upper limits per unit family, in base units (g, ml, pieces) — mirrors the backend's
// counts/config.py ABSOLUTE_LIMIT_BASE_QTY. Constants only; the server does the confirming.
export const ABSOLUTE_LIMIT_BASE_QTY: Record<string, number> = {
  weight: 500000,
  volume: 500000,
  count: 5000,
};

// A weight/volume item's own base unit plus every entry-only alias that converts cleanly to it.
const FAMILY_ENTRY_FACTORS: Record<string, Record<string, number>> = {
  [UnitFamily.WEIGHT]: { g: 1, kg: 1000, tonne: 1000000 },
  [UnitFamily.VOLUME]: { ml: 1, L: 1000 },
};

// Base-unit storage precision (3dp, Decision 4) and price precision (4dp, Decision 1).
export const QUANTITY_DECIMALS = 3;
export const PRICE_DECIMALS = 4;
// How far a stored amount rolls up for display (1,000 g -> kg, 1,000 ml -> L) and back.
export const MAJOR_UNIT_FOR_FAMILY: Record<string, string> = {
  [UnitFamily.WEIGHT]: 'kg',
  [UnitFamily.VOLUME]: 'L',
};
export const MAJOR_UNIT_FACTOR = 1000;

export class UnitEntryError extends Error {}

/** The minimal stock-item shape every function below needs — a real StockItem satisfies this. */
export type UnitStockItem = {
  unit: string;
  unit_family: string;
  pack_size_base_qty: string | number | null;
  /** What a pack is called (crate, box, ...); optional so older callers still type-check. */
  pack_name?: string;
};

/** Every entry unit this stock item accepts, mapped to its "how many base units is one of these"
 * factor — mirrors backend's `entry_units_for`. A count-family item (or a weight/volume item with
 * no pack size set) only ever accepts its own unit, factor 1. */
export function entryUnitsFor(stockItem: UnitStockItem): Record<string, number> {
  const factors = { ...(FAMILY_ENTRY_FACTORS[stockItem.unit_family] ?? {}) };
  const packSize = Number(stockItem.pack_size_base_qty);
  if (Object.keys(factors).length === 0) {
    const own: Record<string, number> = { [stockItem.unit]: 1 };
    if (stockItem.pack_size_base_qty && Number.isFinite(packSize)) {
      for (const packUnit of PACK_ENTRY_UNITS) {
        if (packUnit !== stockItem.unit) own[packUnit] = packSize;
      }
    }
    return own;
  }
  if (stockItem.pack_size_base_qty && Number.isFinite(packSize)) {
    for (const packUnit of PACK_ENTRY_UNITS) factors[packUnit] = packSize;
  }
  return factors;
}

function unitErrorMessage(unit: string, stockItem: UnitStockItem): string {
  if (PACK_ENTRY_UNITS.has(unit) && !stockItem.pack_size_base_qty) {
    return 'Set this item’s pack size before entering crates/packs/trays/packets/bags/tins.';
  }
  const allowed = Object.keys(entryUnitsFor(stockItem)).sort().join(', ');
  return `Enter this item's quantity in one of: ${allowed}.`;
}

function roundTo(value: number, decimals: number): number {
  const factor = 10 ** decimals;
  return Math.round(value * factor) / factor;
}

/** A typed quantity, in `entryUnit` (null/undefined means "already the item's own base unit"),
 * converted down to the stock item's base unit. Throws UnitEntryError for a unit this item doesn't
 * accept — same rule as the backend's `convert_entry_quantity`. */
export function convertEntryQuantity(
  quantity: number,
  entryUnit: string | null | undefined,
  stockItem: UnitStockItem,
): number {
  const unit = entryUnit || stockItem.unit;
  const factors = entryUnitsFor(stockItem);
  if (!(unit in factors)) throw new UnitEntryError(unitErrorMessage(unit, stockItem));
  return roundTo(quantity * factors[unit], QUANTITY_DECIMALS);
}

/** "Rs 280 per kg" -> price per base unit (e.g. per gram), same entry-unit rules as above. */
export function convertEntryPrice(
  pricePerEntryUnit: number,
  entryUnit: string | null | undefined,
  stockItem: UnitStockItem,
): number {
  const unit = entryUnit || stockItem.unit;
  const factors = entryUnitsFor(stockItem);
  if (!(unit in factors)) throw new UnitEntryError(unitErrorMessage(unit, stockItem));
  return roundTo(pricePerEntryUnit / factors[unit], PRICE_DECIMALS);
}

/** Up to 2 decimals, whole numbers shown without a trailing ".00"/".X0" — e.g. 3.2, not 3.20; 999,
 * not 999.00. Mirrors backend's `_trim`. */
function trim(value: number, places = 2): number {
  let quantized = roundTo(value, places);
  // A small amount never shows as 0 (0.005 pack): keep three decimals, at least 0.001.
  if (quantized === 0 && value !== 0) quantized = Math.max(roundTo(value, 3), 0.001);
  if (Number.isInteger(quantized)) return quantized;
  for (let shorter = 1; shorter < places; shorter += 1) {
    const cut = roundTo(quantized, shorter);
    if (quantized === cut) return cut;
  }
  return quantized;
}

/** A stored base-unit amount rolled up for display: >=1,000 g/ml shows as kg/L (up to 2 decimals),
 * otherwise the plain base number. Mirrors backend's `display_quantity`. */
export function displayQuantity(baseQty: number, unit: string): [number, string] {
  const family = unitFamily(unit);
  const majorUnit = MAJOR_UNIT_FOR_FAMILY[family];
  if (majorUnit !== undefined && baseQty >= MAJOR_UNIT_FACTOR) {
    return [trim(baseQty / MAJOR_UNIT_FACTOR), majorUnit];
  }
  // Packs and pieces are small fractions of a whole: up to three decimals (0.005 pack).
  return [trim(baseQty, majorUnit === undefined ? 3 : 2), unit];
}

/** The owner-facing price — always per kg/L for a weight/volume item, unchanged for anything else.
 * Mirrors backend's `display_price_per_major_unit`. */
export function displayPricePerMajorUnit(basePrice: number | null, unit: string): number | null {
  if (basePrice === null) return null;
  const family = unitFamily(unit);
  if (family === UnitFamily.WEIGHT || family === UnitFamily.VOLUME) {
    return roundTo(basePrice * MAJOR_UNIT_FACTOR, 2);
  }
  return roundTo(basePrice, 2);
}

/** A plain-decimal parse that also accepts a comma in place of a dot ("1,5") — same tolerance the
 * old ingredient-only module gave dish amounts, now shared by every quantity field. Returns null
 * for anything that isn't a positive-or-zero plain number. */
export function parseDecimalInput(raw: string): number | null {
  const normalised = raw.trim().replace(',', '.');
  if (!/^\d+(\.\d+)?$/.test(normalised)) return null;
  return Number(normalised);
}

/** The kind (Count / Weight / Volume) the unit picker shows. It follows the unit only when the unit's
 * own kind changed (a name guess, an item loading); a tap on a kind chip is kept even though the
 * unit still belongs to the old kind until a new one is chosen. */
export function nextPickerFamily<T extends string>(
  chosen: T | null,
  previousValueFamily: T | null,
  valueFamily: T | null,
): T | null {
  return valueFamily !== previousValueFamily && valueFamily ? valueFamily : chosen;
}
