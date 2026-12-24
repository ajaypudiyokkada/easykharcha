import type { CountFormArea, CountFormItem } from '../api/counts';
import { isChanged, isSameAsBefore } from './prefill';

export type AreaGroup = { id: number | null; name: string; items: CountFormItem[] };

/** The items grouped by the shelf they are kept on, in the shelves' own walking order. An item whose
 * shelf is not set (or no longer exists) goes under "Other", last. Empty shelves are left out. */
export function groupByArea(
  items: CountFormItem[],
  areas: CountFormArea[],
  otherLabel: string,
): AreaGroup[] {
  const ordered = [...areas].sort((a, b) => a.order - b.order || a.id - b.id);
  const known = new Set(ordered.map((a) => a.id));
  const groups: AreaGroup[] = ordered.map((a) => ({
    id: a.id,
    name: a.name,
    items: items.filter((i) => i.storage_area_id === a.id),
  }));
  const loose = items.filter((i) => i.storage_area_id == null || !known.has(i.storage_area_id));
  if (loose.length > 0) {
    const other = groups.find((g) => g.name.toLowerCase() === otherLabel.toLowerCase());
    if (other) other.items = [...other.items, ...loose];
    else groups.push({ id: null, name: otherLabel, items: loose });
  }
  return groups.filter((g) => g.items.length > 0);
}

type Line = { countedQty: string; confirmed?: boolean };

/** A row that moved (or was never counted) is "to do"; the rest were same as before and are folded away. */
export const isMoved = (item: CountFormItem): boolean => item.moved != null;

/** Counted = typed or changed, or a moved row the person confirmed. */
export function isTouched(item: CountFormItem, line: Line | undefined): boolean {
  const value = line?.countedQty ?? '';
  return isChanged(item, value) || (!!line?.confirmed && value.trim() !== '');
}

/** Done for the shelf's progress: touched, or carried forward untouched with nothing having moved. */
export function isDone(item: CountFormItem, line: Line | undefined): boolean {
  if (isTouched(item, line)) return true;
  return !isMoved(item) && isSameAsBefore(item, line?.countedQty ?? '');
}

/** The Save label's two numbers: rows counted (touched) and rows kept as before. */
export function countedAndKept(
  items: CountFormItem[],
  lines: Record<number, Line | undefined>,
): { counted: number; kept: number } {
  let counted = 0;
  let kept = 0;
  for (const item of items) {
    const line = lines[item.id];
    if (isTouched(item, line)) counted += 1;
    else if (isSameAsBefore(item, line?.countedQty ?? '')) kept += 1;
  }
  return { counted, kept };
}
