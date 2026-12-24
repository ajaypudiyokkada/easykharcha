import type { StockItem } from '../api/stock';
import { convertEntryQuantity, parseDecimalInput } from '../units';

export type PlateRow = { stockItemId: number | null; amount: string; entryUnit: string | null };

/** One line's cost: its amount (in its stock unit) times the item's latest price, falling back to the
 * usual price. null when the amount or the price is not known. */
export function rowCost(row: PlateRow, item: StockItem | undefined): number | null {
  if (!item) return null;
  const amount = parseDecimalInput(row.amount);
  const priceText = item.last_unit_price ?? item.usual_price;
  if (amount === null || amount <= 0 || priceText === null) return null;
  const price = Number(priceText);
  if (!Number.isFinite(price)) return null;
  try {
    return convertEntryQuantity(amount, row.entryUnit, item) * price;
  } catch {
    return null;
  }
}

export type PlateCost = {
  /** The sum for the rows with a price; the whole plate only when `missing` is empty. */
  total: number;
  /** Names of main items with an amount but no price yet. */
  missing: string[];
  /** The cost as a share of the selling price, 0 when the price is not a number. */
  percent: number;
};

/** What one plate costs: each main item's amount (in its stock unit) times its latest price, falling
 * back to its usual price. Kitchen consumables never count: they are tracked from purchases. */
export function plateCost(
  rows: PlateRow[],
  stockItemsById: Map<number, StockItem>,
  sellingPrice: string,
): PlateCost {
  let total = 0;
  const missing: string[] = [];
  for (const row of rows) {
    const item = row.stockItemId !== null ? stockItemsById.get(row.stockItemId) : undefined;
    if (!item || item.is_consumable) continue;
    const amount = parseDecimalInput(row.amount);
    if (amount === null || amount <= 0) continue;
    const price = Number(item.last_unit_price ?? item.usual_price);
    if (!Number.isFinite(price) || (item.last_unit_price ?? item.usual_price) === null) {
      missing.push(item.name);
      continue;
    }
    try {
      total += convertEntryQuantity(amount, row.entryUnit, item) * price;
    } catch {
      missing.push(item.name);
    }
  }
  const selling = parseDecimalInput(sellingPrice);
  return {
    total,
    missing,
    percent: selling && selling > 0 ? Math.round((total / selling) * 100) : 0,
  };
}
