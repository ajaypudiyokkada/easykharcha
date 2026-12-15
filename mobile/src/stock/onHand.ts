import { strings } from '../strings';
import { displayQuantity, pluralUnit } from '../units';
import { formatIndianNumber, formatDate } from '../format';

type OnHandItem = {
  unit: string;
  stock_on_hand?: string | null;
  on_hand_basis?: 'counted' | 'bought_only' | 'none' | null;
  last_purchased_at: string | null;
};

const s = strings.stock;

function ymd(iso: string, timeZone: string): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone }).format(new Date(iso));
}

/** "48 cans" for a counted item (the last count plus what was bought since); "48 cans · bought
 * today" when it was never counted and only purchases are known; "Not counted yet" otherwise. Count
 * units take their plural ("cans"), weight and volume show kg / L once past 1000. */
export function onHandLabel(item: OnHandItem, timeZone: string, now: Date = new Date()): string {
  if (item.stock_on_hand == null || item.on_hand_basis === 'none' || !item.on_hand_basis) {
    return s.neverCounted;
  }
  const [value, unit] = displayQuantity(Number(item.stock_on_hand), item.unit);
  const qty = `${formatIndianNumber(value)} ${value === 1 ? unit : pluralUnit(unit)}`;
  if (item.on_hand_basis === 'counted') return qty;
  if (!item.last_purchased_at) return qty;
  const today = new Intl.DateTimeFormat('en-CA', { timeZone }).format(now);
  const when =
    ymd(item.last_purchased_at, timeZone) === today
      ? s.boughtToday
      : s.boughtOn(formatDate(item.last_purchased_at, timeZone));
  return `${qty} · ${when}`;
}
