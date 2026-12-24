import type { StockItem } from '../api/stock';
import { displayQuantity, unitFor } from '../units';

const NICE: [number, string][] = [
  [1 / 2, '½'],
  [1 / 3, '⅓'],
  [2 / 3, '⅔'],
  [1 / 4, '¼'],
  [3 / 4, '¾'],
  [1 / 5, '⅕'],
  [1 / 6, '⅙'],
  [1 / 8, '⅛'],
  [1 / 10, '⅒'],
];

/** How much a + / − tap changes an amount, in the item's own unit: 10 g or 10 ml, 1 for pieces. */
export function stepFor(item: Pick<StockItem, 'unit_family'>): number {
  return item.unit_family === 'count' ? 1 : 10;
}

/** What a new line starts at: 100 g, 50 ml or 1 piece. */
export function startAmount(item: Pick<StockItem, 'unit_family'>): number {
  return item.unit_family === 'volume' ? 50 : item.unit_family === 'count' ? 1 : 100;
}

/** "⅙" for 1/6, else a short decimal; "" when the amount is zero. */
export function fractionText(fraction: number): string {
  if (!(fraction > 0)) return '';
  if (fraction >= 1) return String(Math.round(fraction * 100) / 100);
  const near = NICE.find(([value]) => Math.abs(value - fraction) < 0.02);
  return near ? near[1] : String(Math.round(fraction * 100) / 100);
}

/** "⅙ of a 1.5 kg pack", or null when the item has no pack size to compare with. */
export function packFraction(
  amount: number,
  item: Pick<StockItem, 'unit' | 'pack_size_base_qty' | 'pack_name'>,
): string | null {
  const pack = Number(item.pack_size_base_qty);
  if (!(pack > 0) || !(amount > 0)) return null;
  const [value, unit] = displayQuantity(pack, item.unit);
  return `${fractionText(amount / pack)} of a ${value} ${unit} ${item.pack_name || 'pack'}`;
}

/** An amount in the item's base unit, shown with a rolled-up unit: 1500 g -> "1.5 kg". */
export function shownAmount(amount: number, unit: string): string {
  const [value, shownUnit] = displayQuantity(amount, unit);
  return `${value} ${unitFor(shownUnit, value)}`;
}
