/** Must match backend/stock/models.py's Unit choices exactly. No conversion exists between any of
 * these (a stock item is locked to one unit for life) â€” adding one here is purely cosmetic. */
export const UNITS = [
  { value: 'kg', label: 'kg' },
  { value: 'g', label: 'g' },
  { value: 'L', label: 'L' },
  { value: 'ml', label: 'ml' },
  { value: 'piece', label: 'piece' },
  { value: 'pack', label: 'pack' },
  { value: 'dozen', label: 'dozen' },
  { value: 'tonne', label: 'tonne' },
  { value: 'm', label: 'm' },
  { value: 'sheet', label: 'sheet' },
  { value: 'roll', label: 'roll' },
  { value: 'set', label: 'set' },
  { value: 'box', label: 'box' },
  { value: 'bag', label: 'bag' },
  { value: 'tray', label: 'tray' },
  { value: 'bottle', label: 'bottle' },
  { value: 'can', label: 'can' },
  { value: 'packet', label: 'packet' },
] as const;

export type UnitValue = (typeof UNITS)[number]['value'];

/** Setup UX step 1: the short list a new item's unit is picked from — three kinds, a few labels
 * each. Every other `UNITS` label still works for an item that already uses it. */
export const PICKER_UNITS = {
  count: ['piece', 'can', 'bottle', 'packet', 'box'],
  weight: ['kg', 'g'],
  volume: ['L', 'ml'],
} as const;

export type PickerFamily = keyof typeof PICKER_UNITS;

/** The unit pre-selected when a kind is tapped, so the unit is never left empty. */
export const DEFAULT_PICKER_UNIT: Record<PickerFamily, UnitValue> = {
  count: 'piece',
  weight: 'g',
  volume: 'ml',
};
