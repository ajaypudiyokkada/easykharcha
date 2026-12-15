import { formatRupees, formatSoldQty, formatTimeOnly } from '../format';
import { strings } from '../strings';

const s = strings.openOrder;

export type RunningBillOrder = {
  label: string;
  opened_at: string;
  running_total: string;
  items: { name: string; quantity: string; rate: string; amount: string; status: string }[];
};

function center(text: string, width: number): string {
  return ' '.repeat(Math.max(0, Math.floor((width - text.length) / 2))) + text;
}

function leftRight(left: string, right: string, width: number): string {
  const room = Math.max(1, width - right.length - 1);
  return `${left.slice(0, room).padEnd(room)} ${right}`;
}

/** The running bill of an OPEN order as fixed-width receipt lines: what has been ordered so far, not
 * cancelled, and the total so far. It is not an invoice (no number, no tax); printing it leaves the
 * order open. */
export function buildRunningBillLines(
  businessName: string,
  extraHeader: string[],
  order: RunningBillOrder,
  timeZone: string,
  width: number,
): string[] {
  const rule = '-'.repeat(width);
  const lines = [center(businessName, width), ...extraHeader.map((t) => center(t, width))];
  lines.push(rule);
  lines.push(center(s.runningBillTitle, width));
  lines.push(`${order.label}`);
  lines.push(`${s.openedAt(formatTimeOnly(order.opened_at, timeZone))}`);
  lines.push(rule);
  for (const item of order.items) {
    if (item.status !== 'active') continue;
    lines.push(
      leftRight(`${formatSoldQty(item.quantity)} × ${item.name}`, formatRupees(item.amount), width),
    );
  }
  lines.push(rule);
  lines.push(leftRight(s.totalSoFar, formatRupees(order.running_total), width));
  lines.push(rule);
  lines.push(center(s.runningBillNote, width));
  return lines;
}
