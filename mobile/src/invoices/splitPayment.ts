/** Step P1: the payment lines of a bill, as plain data and plain money maths (paise, whole numbers).
 * No screen code here, so `scripts/check_payment_lines.mjs` can pin every rule.
 *
 * A bill is paid by one or more lines (mode, the amount it pays of the bill, who paid, and for cash how
 * much was handed over). The lines must add up to the bill total exactly. If they add up to MORE, the
 * extra is either a tip or (when a cash line can take it) cash to give back. A tip is never part of
 * the bill, its tax or the printed bill. */

import type { PaymentModeKey } from '../api/invoices';
import { parseScaled } from './money';

export type PayLine = {
  key: string;
  mode: PaymentModeKey | '';
  /** What this line pays of the bill, as typed ("300" or "300.50"). */
  amount: string;
  /** Cash lines only: the cash handed over, as typed. */
  received: string;
  payer: string;
  /** The id of an already-uploaded proof photo (non-cash lines). */
  proofId: number | null;
  /** Step F-a: the extra handed over on this line was answered "Return as cash" (screen only). */
  returned?: boolean;
};

export type TipMode = 'cash' | 'upi';
export type TipValue = { amount: string; mode: TipMode };
export type SplitPayment = { lines: PayLine[]; tip: TipValue | null };

export const PAYER_MAX = 40;
export const QUICK_NOTES = [100, 200, 500] as const;
export const SPLIT_MIN = 2;
export const SPLIT_MAX = 10;

let counter = 0;
export function newLineKey(): string {
  counter += 1;
  return `pay-${Date.now().toString(36)}-${counter}`;
}

export const paise = (text: string): number => parseScaled(text, 2) ?? 0;
export const toText = (p: number): string => {
  const whole = Math.floor(p / 100);
  const cents = p % 100;
  return cents === 0 ? String(whole) : `${whole}.${String(cents).padStart(2, '0')}`;
};

export function emptyLine(mode: PaymentModeKey | '' = '', amount = ''): PayLine {
  return { key: newLineKey(), mode, amount, received: '', payer: '', proofId: null };
}

/** The starting point: one line for the whole bill, mode still to be chosen. */
export function startSplit(totalPaise: number): SplitPayment {
  return { lines: [emptyLine('', toText(totalPaise))], tip: null };
}

export const linePaise = (line: PayLine): number => paise(line.amount);
/** True when an amount received was typed and it is less than the amount on the line. */
export const receivedShort = (line: PayLine): boolean =>
  line.received.trim() !== '' && paise(line.received) < linePaise(line);
/** What a line really paid: the amount, but never more than what was received when that is less. */
const countedPaise = (line: PayLine): number =>
  receivedShort(line) ? paise(line.received) : linePaise(line);
export const paidPaise = (split: SplitPayment): number =>
  split.lines.reduce((sum, line) => sum + countedPaise(line), 0);
export const stillPaise = (totalPaise: number, split: SplitPayment): number =>
  Math.max(0, totalPaise - paidPaise(split));
export const extraPaise = (totalPaise: number, split: SplitPayment): number =>
  Math.max(0, paidPaise(split) - totalPaise);

/** Fully paid: the lines add up to the bill exactly. */
export const isFullyPaid = (totalPaise: number, split: SplitPayment): boolean =>
  split.lines.length > 0 && paidPaise(split) === totalPaise;

/** Change to give back (never negative): what was received on the line minus the amount applied to
 * the bill. Blank received means none was noted. Change always comes from the cash drawer, whatever
 * the mode of the line (a UPI line paid 700 for a 635 bill: received 700, change 65). */
export function changePaise(line: PayLine): number {
  if (line.received.trim() === '') return 0;
  return Math.max(0, paise(line.received) - linePaise(line));
}

/** "Exact" is the amount itself; ₹100 / ₹200 / ₹500 round the amount UP to the next such note. */
export function quickReceived(amountPaise: number, note: number | 'exact'): number {
  if (note === 'exact') return amountPaise;
  const unit = note * 100;
  return Math.max(unit, Math.ceil(amountPaise / unit) * unit);
}

/** A new line for what is still to pay (UPI unless changed). */
export function addLine(totalPaise: number, split: SplitPayment): SplitPayment {
  const still = stillPaise(totalPaise, split);
  return { ...split, lines: [...split.lines, emptyLine('upi', still > 0 ? toText(still) : '')] };
}

/** With one line left, it pays the whole bill again. */
export function removeLine(totalPaise: number, split: SplitPayment, key: string): SplitPayment {
  const lines = split.lines.filter((line) => line.key !== key);
  if (lines.length === 0) return startSplit(totalPaise);
  if (lines.length === 1) return { ...split, lines: [{ ...lines[0], amount: toText(totalPaise) }] };
  return { ...split, lines };
}

/** N equal shares named Person 1..N; any rounding goes on the last one. Modes are left to choose. */
export function splitEqually(
  totalPaise: number,
  count: number,
  personName: (n: number) => string = (n) => `Person ${n}`,
): SplitPayment {
  const n = Math.min(SPLIT_MAX, Math.max(SPLIT_MIN, Math.floor(count)));
  const share = Math.floor(totalPaise / n);
  const lines = Array.from({ length: n }, (_, i) => ({
    ...emptyLine('', toText(i === n - 1 ? totalPaise - share * (n - 1) : share)),
    payer: personName(i + 1),
  }));
  return { lines, tip: null };
}

/** Extra paid becomes a tip: the line amounts are trimmed (from the last line backwards) back to the
 * bill total and the extra is the tip, in the mode of the last line (UPI when that is card/bank). */
export function extraAsTip(totalPaise: number, split: SplitPayment): SplitPayment {
  const extra = extraPaise(totalPaise, split);
  if (extra === 0) return split;
  const lines = trimLines(split.lines, extra);
  const last = split.lines[split.lines.length - 1];
  const mode: TipMode = last.mode === 'cash' ? 'cash' : 'upi';
  const already = split.tip ? paise(split.tip.amount) : 0;
  return { lines, tip: { amount: toText(already + extra), mode } };
}

/** Step F-a: the customer handed over more than a digital line's amount (UPI 400 on a 360 bill).
 * The extra is a tip: it moves to the tip and the line goes back to what it pays (received cleared). */
export function lineExtraAsTip(split: SplitPayment, key: string): SplitPayment {
  const line = split.lines.find((l) => l.key === key);
  if (!line) return split;
  const extra = changePaise(line);
  if (extra === 0) return split;
  const mode: TipMode = line.mode === 'cash' ? 'cash' : 'upi';
  const already = split.tip ? paise(split.tip.amount) : 0;
  return {
    lines: split.lines.map((l) => (l.key === key ? { ...l, received: '', returned: false } : l)),
    tip: { amount: toText(already + extra), mode },
  };
}

/** Extra paid is given back as cash: the last line that can take it (any mode) is trimmed, and what
 * it was paid stays as received, so the change to return is the extra. A UPI line paid 700 for a
 * 635 bill becomes amount 635, received 700, change 65. Null only when no line is big enough. */
export function extraAsChange(totalPaise: number, split: SplitPayment): SplitPayment | null {
  const extra = extraPaise(totalPaise, split);
  if (extra === 0) return split;
  for (let i = split.lines.length - 1; i >= 0; i -= 1) {
    const line = split.lines[i];
    if (linePaise(line) - extra < 1) continue;
    const handed = Math.max(paise(line.received), linePaise(line));
    const lines = split.lines.map((l, index) =>
      index === i ? { ...l, amount: toText(linePaise(l) - extra), received: toText(handed) } : l,
    );
    return { ...split, lines };
  }
  return null;
}

function trimLines(lines: PayLine[], extra: number): PayLine[] {
  const out = lines.map((line) => ({ ...line }));
  let left = extra;
  for (let i = out.length - 1; i >= 0 && left > 0; i -= 1) {
    const have = linePaise(out[i]);
    const cut = Math.min(have, left);
    out[i].amount = toText(have - cut);
    left -= cut;
  }
  return out.filter((line) => linePaise(line) > 0);
}

export type SplitErrors = {
  /** Keyed by line key. */
  lines: Record<
    string,
    { mode?: string; amount?: string; received?: string; proof?: string; payer?: string }
  >;
  /** About the whole payment: still to pay, or extra to resolve. */
  total?: string;
};

/** Everything the server will check, so the screen can say it first. `words` is the screen text. */
export function validateSplit(
  totalPaise: number,
  split: SplitPayment,
  requireProof: boolean,
  words: {
    modeRequired: string;
    amountRequired: string;
    receivedLess: string;
    proofRequired: string;
    payerTooLong: string;
    stillToPay: (p: number) => string;
    extraPaid: (p: number) => string;
  },
  /** Step P2: a bill that may be saved part paid (Create invoice) does not need to be fully paid. */
  allowBalance = false,
): SplitErrors {
  const errors: SplitErrors = { lines: {} };
  for (const line of split.lines) {
    const row: SplitErrors['lines'][string] = {};
    if (line.mode === '') row.mode = words.modeRequired;
    if (parseScaled(line.amount, 2) === null || linePaise(line) <= 0) {
      row.amount = words.amountRequired;
    }
    if (line.received.trim() !== '') {
      if (parseScaled(line.received, 2) === null || paise(line.received) < linePaise(line)) {
        row.received = words.receivedLess;
      }
    }
    if (requireProof && line.mode !== '' && line.mode !== 'cash' && line.proofId === null) {
      row.proof = words.proofRequired;
    }
    if (line.payer.trim().length > PAYER_MAX) row.payer = words.payerTooLong;
    if (Object.keys(row).length > 0) errors.lines[line.key] = row;
  }
  const still = stillPaise(totalPaise, split);
  const extra = extraPaise(totalPaise, split);
  if (still > 0 && !allowBalance) errors.total = words.stillToPay(still);
  else if (extra > 0) errors.total = words.extraPaid(extra);
  return errors;
}

export const hasSplitErrors = (errors: SplitErrors): boolean =>
  Boolean(errors.total) || Object.keys(errors.lines).length > 0;

/** The `payment` body for the server: the lines, and the tip when there is one. */
export function paymentBody(split: SplitPayment): {
  lines: {
    mode: string;
    amount: string;
    cash_received?: string;
    payer_name?: string;
    proof_id?: number;
  }[];
  tip?: { amount: string; mode: TipMode };
} {
  const lines = split.lines.map((line) => ({
    mode: line.mode,
    amount: toText(linePaise(line)),
    ...(line.received.trim() !== '' ? { cash_received: toText(paise(line.received)) } : {}),
    ...(line.payer.trim() !== '' ? { payer_name: line.payer.trim() } : {}),
    ...(line.mode !== 'cash' && line.proofId !== null ? { proof_id: line.proofId } : {}),
  }));
  const tipPaise = split.tip ? paise(split.tip.amount) : 0;
  return tipPaise > 0 && split.tip
    ? { lines, tip: { amount: toText(tipPaise), mode: split.tip.mode } }
    : { lines };
}

/** "Cash ₹300 + UPI ₹335" for a list row or a heading. `label` names a mode, `money` formats paise. */
export function linesSummary(
  lines: { mode: string; amount: string }[],
  label: (mode: string) => string,
  money: (paise: number) => string,
): string {
  return lines.map((line) => `${label(line.mode)} ${money(paise(line.amount))}`).join(' + ');
}
