/** Money and date formatting — Indian grouping (₹1,23,456) and the business's own timezone, not the
 * device's. Kept separate from strings.ts since these are formatters, not fixed copy. */

import { strings } from './strings';
import { displayPricePerMajorUnit, displayQuantity, unitFor } from './units';

const RUPEE_WHOLE = new Intl.NumberFormat('en-IN', {
  style: 'currency',
  currency: 'INR',
  maximumFractionDigits: 0,
});
const RUPEE_PAISE = new Intl.NumberFormat('en-IN', {
  style: 'currency',
  currency: 'INR',
  minimumFractionDigits: 2,
  maximumFractionDigits: 2,
});

/** The one money formatter: `"1280.00"` -> `"₹1,280"`, `"1280.5"` -> `"₹1,280.50"`. Indian grouping
 * (₹12,34,567); no decimals when the amount is whole, two when it is not. */
export function formatRupees(amount: string | number): string {
  const value = typeof amount === 'string' ? Number(amount) : amount;
  if (!Number.isFinite(value)) return RUPEE_WHOLE.format(0);
  const paise = Math.round(value * 100);
  return paise % 100 === 0 ? RUPEE_WHOLE.format(paise / 100) : RUPEE_PAISE.format(paise / 100);
}

/** Today's date for the Today header, in the business's own time zone ("Tuesday, 15 Dec"). */
export function formatTodayLong(timeZone: string, now: Date = new Date()): string {
  return new Intl.DateTimeFormat('en-IN', {
    weekday: 'long',
    day: 'numeric',
    month: 'short',
    timeZone,
  }).format(now);
}

/** A sold quantity for a person: whole numbers show as "7", fractions up to 2 places with the
 * trailing zeros trimmed ("1.5", "0.25"). Never "7.000". */
export function formatSoldQty(value: string | number): string {
  const n = typeof value === 'string' ? Number(value) : value;
  if (!Number.isFinite(n)) return '0';
  return new Intl.NumberFormat('en-IN', { maximumFractionDigits: 2 }).format(n);
}

/** A plain number in Indian grouping, no currency symbol — for quantities, counts. */
export function formatIndianNumber(value: number): string {
  return new Intl.NumberFormat('en-IN').format(value);
}

/** An ISO datetime string, shown in the business's own timezone — never the device's, so "today"
 * means the same thing to everyone looking at the same business. */
export function formatDateTime(iso: string, timeZone: string): string {
  return new Intl.DateTimeFormat('en-IN', {
    timeZone,
    day: 'numeric',
    month: 'short',
    hour: 'numeric',
    minute: '2-digit',
  }).format(new Date(iso));
}

/** "15 Dec, 3:47 pm": a short date and time for a small box, in the business's own time zone. */
export function formatShortDateTime(iso: string, timeZone: string): string {
  const when = new Date(iso);
  const date = new Intl.DateTimeFormat('en-IN', dayStyle(when, timeZone)).format(when);
  const time = new Intl.DateTimeFormat('en-IN', {
    timeZone,
    hour: 'numeric',
    minute: '2-digit',
    hour12: true,
  })
    .format(when)
    .toLowerCase();
  return `${date}, ${time}`;
}

/** Day and month, plus the year only when it is not the current year (in that time zone):
 * "20 Dec", or "20 Dec 2025". The one date style everywhere. */
function dayStyle(when: Date, timeZone: string): Intl.DateTimeFormatOptions {
  const year = (d: Date) =>
    new Intl.DateTimeFormat('en-IN', { timeZone, year: 'numeric' }).format(d);
  const base: Intl.DateTimeFormatOptions = { timeZone, day: 'numeric', month: 'short' };
  return year(when) === year(new Date()) ? base : { ...base, year: 'numeric' };
}

/** A business day ("2026-12-10") as "10 Dec" (or "10 Dec 2025" in another year). */
export function formatBusinessDay(day: string): string {
  const when = new Date(`${day}T00:00:00Z`);
  return new Intl.DateTimeFormat('en-IN', dayStyle(when, 'UTC')).format(when);
}

export function formatDate(iso: string, timeZone: string): string {
  const when = new Date(iso);
  return new Intl.DateTimeFormat('en-IN', dayStyle(when, timeZone)).format(when);
}

/** U1b-3b-3: the one place a stock quantity turns into on-screen text. A raw base-unit amount
 * (`500` g, `3200` ml) must never reach a screen directly — always through this, so it reads as
 * `0.5 kg` / `3.2 L` instead. Pass `display` when the API already rolled the value up (most
 * endpoints do, via `display_quantity`/`display_unit` or the plural `display_*` fields on a
 * gap line); otherwise this falls back to computing it client-side with the shared units module. */
export function formatQty(
  quantity: string | number | null,
  unit: string,
  display?: { quantity: string | number | null; unit: string },
): string {
  if (display) {
    if (display.quantity === null || display.quantity === undefined) return '—';
    return `${display.quantity} ${display.unit}`;
  }
  if (quantity === null || quantity === undefined) return '—';
  const num = typeof quantity === 'string' ? Number(quantity) : quantity;
  if (!Number.isFinite(num)) return '—';
  const [value, resolvedUnit] = displayQuantity(num, unit);
  return `${formatIndianNumber(value)} ${resolvedUnit}`;
}

/** Like `formatQty`, but the unit agrees with the number: "1 can", "40 pieces", "1.5 kg". */
export function formatQtyPlural(quantity: string | number | null, unit: string): string {
  if (quantity === null || quantity === undefined) return '—';
  const num = typeof quantity === 'string' ? Number(quantity) : quantity;
  if (!Number.isFinite(num)) return '—';
  const [value, resolvedUnit] = displayQuantity(num, unit);
  return `${formatIndianNumber(value)} ${unitFor(resolvedUnit, value)}`;
}

/** A per-unit price (`usual_price`, `unit_cost_at_entry`, ...), always shown per kg/L for a
 * weight/volume item — never the raw per-gram/per-ml figure that's actually stored. Pass
 * `displayPrice` when the API already converted it; otherwise falls back to the shared units
 * module, same rule as `formatQty`. */
export function formatPricePerUnit(
  basePrice: string | number | null,
  unit: string,
  displayPrice?: string | number | null,
): string {
  if (displayPrice !== undefined && displayPrice !== null) {
    return formatRupees(displayPrice);
  }
  if (basePrice === null || basePrice === undefined) return '—';
  const num = typeof basePrice === 'string' ? Number(basePrice) : basePrice;
  if (!Number.isFinite(num)) return '—';
  const perMajorUnit = displayPricePerMajorUnit(num, unit);
  return perMajorUnit === null ? '—' : formatRupees(perMajorUnit);
}

/** "8:02 PM": just the time of an ISO datetime, in the business's own timezone. */
export function formatTimeOnly(iso: string, timeZone: string): string {
  return new Intl.DateTimeFormat('en-IN', { timeZone, hour: 'numeric', minute: '2-digit' }).format(
    new Date(iso),
  );
}

/** How long something has been open: "12m", "2h 41m", and "5d" once it is days old. */
export function formatDuration(minutes: number): string {
  const m = Math.max(0, Math.floor(minutes));
  if (m < 60) return strings.floorBoard.durationMin(m);
  if (m < 1440) return strings.floorBoard.durationHour(Math.floor(m / 60), m % 60);
  return strings.floorBoard.durationDay(Math.floor(m / 1440), Math.floor((m % 1440) / 60));
}
