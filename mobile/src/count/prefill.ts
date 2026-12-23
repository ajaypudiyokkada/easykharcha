import type { CountFormItem } from '../api/counts';
import { defaultEntryUnit } from '../forms/QuantityInput';
import { formatIndianNumber } from '../format';
import { displayQuantity, entryUnitsFor, unitFor } from '../units';

/** What a count row starts at (the previous count's value minus the wastage since), typed the way the
 * row shows it — in the item's usual entry unit (kg, L, or its own unit). No rounding beyond a
 * millionth, so an untouched row is saved at exactly the value the server sent. null when the item
 * was never counted (blank row) or the form carries no prefill. */
export function prefillText(item: CountFormItem): string | null {
  if (item.prefill_qty == null) return null;
  const base = Number(item.prefill_qty);
  if (!Number.isFinite(base)) return null;
  const factor = entryUnitsFor(item)[defaultEntryUnit(item)] ?? 1;
  return String(parseFloat((base / factor).toFixed(6)));
}

function amount(quantity: string, unit: string): string {
  const [value, shown] = displayQuantity(Number(quantity), unit);
  return `${formatIndianNumber(value)} ${unitFor(shown, value)}`;
}

/** "−160 g wastage since last count": only on a row where wastage was taken off. */
export function prefillNote(item: CountFormItem, text: (amount: string) => string): string | null {
  if (!item.prefill_wastage) return null;
  return text(amount(item.prefill_wastage, item.unit));
}

/** A row is "same as before" when it still holds the pre-filled value. */
export function isSameAsBefore(item: CountFormItem, countedQty: string): boolean {
  const start = prefillText(item);
  return start !== null && countedQty.trim() === start;
}

/** A row differs from where the form started it: edited, or counted with no starting value. */
export function isChanged(item: CountFormItem, countedQty: string): boolean {
  if (countedQty.trim() === '') return false;
  return !isSameAsBefore(item, countedQty);
}
