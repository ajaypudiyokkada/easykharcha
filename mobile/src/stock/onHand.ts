import { strings } from '../strings';
import { displayQuantity, pluralUnit } from '../units';
import { formatIndianNumber } from '../format';

export type OnHandItem = {
  unit: string;
  stock_on_hand?: string | null;
  on_hand_basis?: 'counted' | 'bought_only' | 'none' | null;
};

const s = strings.stock;

/** "48 cans": the last count plus what was bought since, minus wastage and usage (the server works
 * it out). An item bought but never counted shows what was bought; one with neither says
 * "Not counted yet". Count units take their plural ("cans"), weight and volume show kg / L past 1000. */
export function onHandLabel(item: OnHandItem): string {
  if (item.stock_on_hand == null || item.on_hand_basis === 'none' || !item.on_hand_basis) {
    return s.neverCounted;
  }
  const [value, unit] = displayQuantity(Number(item.stock_on_hand), item.unit);
  return `${formatIndianNumber(value)} ${value === 1 ? unit : pluralUnit(unit)}`;
}

/** The line under the number: bought but never counted asks for it in the next count. */
export function onHandHint(item: OnHandItem): string | null {
  return item.on_hand_basis === 'bought_only' ? s.boughtNotCounted : null;
}

/** Neither counted nor bought: the row offers a Count link. */
export function needsFirstCount(item: OnHandItem): boolean {
  return !item.on_hand_basis || item.on_hand_basis === 'none';
}
