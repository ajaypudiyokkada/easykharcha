import type { CountFormItem } from '../api/counts';
import { defaultEntryUnit } from '../forms/QuantityInput';
import { formatIndianNumber } from '../format';
import { displayQuantity, entryUnitsFor, unitFor } from '../units';

/** What an opening count starts each row at (the last closing count, minus wastage, plus purchases),
 * typed the way the row shows it — in the item's usual entry unit (kg, L, or its own unit). No
 * rounding beyond a millionth, so an untouched row is saved at exactly the value the server sent.
 * null when the form carries no prefill (a closing count, no closing yet, or a blind count). */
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

/** "−2 L wastage · +5 kg bought" for a row the wastage or purchases since the closing count moved. */
export function prefillNote(
  item: CountFormItem,
  words: { wastage: string; bought: string },
): string | null {
  const parts: string[] = [];
  if (item.prefill_wastage)
    parts.push(`−${amount(item.prefill_wastage, item.unit)} ${words.wastage}`);
  if (item.prefill_bought) parts.push(`+${amount(item.prefill_bought, item.unit)} ${words.bought}`);
  return parts.length > 0 ? parts.join(' · ') : null;
}

/** A row differs from the last closing count: wastage or a purchase moved it, or someone edited it. */
export function isChanged(item: CountFormItem, countedQty: string): boolean {
  if (item.prefill_qty == null) return false;
  if (item.prefill_wastage || item.prefill_bought) return true;
  return countedQty.trim() !== (prefillText(item) ?? '');
}
