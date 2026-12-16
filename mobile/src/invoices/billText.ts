/** The one place a customer bill becomes text. `buildBillLines` is the WhatsApp message;
 * `buildReceiptLines` is the same content laid out for a narrow (about 58mm) printed receipt.
 * Header lines (name, address, phone, GSTIN) appear only when set; Subtotal and Tax rows only when
 * the invoice itself charged tax (its own stored amount, never today's setting).
 * `scripts/check_bill_text.mjs` pins the exact output. */

import { strings } from '../strings';
import { formatPaise, parseScaled } from './money';

export type BillBusiness = {
  name: string;
  address: string;
  phone: string;
  gstin: string;
};

/** The parts of an Invoice (api/invoices.ts) a bill needs. */
export type BillInvoice = {
  number: string;
  sale_date: string;
  subtotal: string;
  tax_rate: string;
  tax_amount: string;
  total: string;
  payment_status: 'paid' | 'unpaid' | 'part_paid' | 'on_tab';
  payment_mode: string;
  /** Step P2: shown as "Paid ₹X · Balance due ₹Y" while part paid. Never the tip. */
  paid_total?: string;
  balance_due?: string;
  /** Step P1: the payment lines. The printed bill may say what was received and the change; the
   * WhatsApp text never does. A tip is never part of a bill. */
  payments?: {
    mode: string;
    amount: string;
    cash_received?: string | null;
    change_given?: string;
  }[];
  lines: {
    name: string;
    quantity: string | null;
    rate: string | null;
    amount: string | null;
    sac_code?: string;
  }[];
  /** Step 90: the GST snapshot; absent on a customer bill. */
  document_type?: 'customer_bill' | 'tax_invoice' | 'bill_of_supply';
  gst_number?: string;
  seller_name?: string;
  seller_gstin?: string;
  seller_address?: string;
  tax_summary?: { rate: string; taxable: string; cgst: string; sgst: string }[];
  legal_note?: string;
  /** "Order: Table 4 · Token T-042", set by the caller when the invoice came from an order and the
   * business shows the token on the bill. */
  order_line?: string;
};

const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

/** "2026-11-20" -> "20 Nov 2026" (a plain calendar date, no timezone involved). */
export function billDate(isoDate: string): string {
  const [year, month, day] = isoDate.split('-').map(Number);
  return `${day} ${MONTHS[month - 1]} ${year}`;
}

const paise = (value: string | null): number => parseScaled(value ?? '', 2) ?? 0;
const money = (value: string | null): string => formatPaise(paise(value));
const quantity = (value: string | null): string => String(Number(value ?? 0));

const MODE_WORDS: Record<string, string> = {
  cash: 'cash',
  upi: 'UPI',
  card: 'card',
  bank_transfer: 'bank transfer',
};

const LIST_MODE_WORDS: Record<string, string> = {
  cash: 'Cash',
  upi: 'UPI',
  card: 'Card',
  bank_transfer: 'Bank transfer',
};

/** " (received ₹500, change ₹200)" for a line that noted what was received. */
function receivedNote(line: { cash_received?: string | null; change_given?: string }): string {
  if (line.cash_received === null || line.cash_received === undefined) return '';
  return ` (received ${money(line.cash_received)}, change ${money(line.change_given ?? '0')})`;
}

/** How the bill was paid: "Payment: Paid by UPI" for one line, "Paid: Cash ₹300, UPI ₹335" for
 * several, "Payment: Unpaid", and "Balance due ₹X" on a part-paid bill. `withReceived` (the printed bill
 * only) adds "(received ₹500, change ₹200)". Never the word "split", never the tip. */
function paymentLines(invoice: BillInvoice, withReceived = false): string[] {
  if (invoice.payment_status === 'on_tab') return ['Payment: On tab'];
  if (invoice.payment_status === 'unpaid') return ['Payment: Unpaid'];
  const partPaid = invoice.payment_status === 'part_paid';
  const due = partPaid ? [`Balance due ${money(invoice.balance_due ?? '0')}`] : [];
  const lines = invoice.payments ?? [];
  if (lines.length === 0) {
    const word = MODE_WORDS[invoice.payment_mode];
    return [word ? `Payment: Paid by ${word}` : 'Payment: Paid', ...due];
  }
  if (lines.length === 1 && !partPaid) {
    const only = lines[0];
    const word = MODE_WORDS[only.mode];
    return [
      (word ? `Payment: Paid by ${word}` : 'Payment: Paid') +
        (withReceived ? receivedNote(only) : ''),
    ];
  }
  const parts = lines.map(
    (line) =>
      `${LIST_MODE_WORDS[line.mode] ?? line.mode} ${money(line.amount)}` +
      (withReceived ? receivedNote(line) : ''),
  );
  return [`Paid: ${parts.join(', ')}`, ...due];
}

/** The order/token line, wrapped for a narrow receipt when a width is given. */
function orderLines(invoice: BillInvoice, width?: number): string[] {
  if (!invoice.order_line) return [];
  return width ? wrap(invoice.order_line, width) : [invoice.order_line];
}

/** "Order: Table 4 · Token T-042" (no label: just "Token T-042"; several tokens: "T-042, T-051"). */
export function orderBillLine(label: string | null | undefined, displays: string[]): string {
  const token = `Token ${displays.join(', ')}`;
  return label ? `Order: ${label} · ${token}` : token;
}

function chargedTax(invoice: BillInvoice): boolean {
  return paise(invoice.tax_amount) > 0;
}

function taxLabel(invoice: BillInvoice): string {
  return `Tax ${Number(invoice.tax_rate)}%`;
}

function headerLines(business: BillBusiness): string[] {
  const lines = [business.name.trim()];
  if (business.address.trim()) lines.push(business.address.trim());
  if (business.phone.trim()) lines.push(business.phone.trim());
  if (business.gstin.trim()) lines.push(`GSTIN: ${business.gstin.trim()}`);
  return lines.filter(Boolean);
}

const g = strings.gstInvoice;

function isGst(invoice: BillInvoice): boolean {
  return invoice.document_type === 'tax_invoice' || invoice.document_type === 'bill_of_supply';
}

/** A GST document's header: the seller's registered name, GSTIN, address and phone. */
function gstHeader(business: BillBusiness, invoice: BillInvoice): string[] {
  const lines = [(invoice.seller_name || business.name).trim()];
  if (invoice.seller_gstin) lines.push(g.gstin(invoice.seller_gstin));
  if (invoice.seller_address?.trim()) lines.push(invoice.seller_address.trim());
  if (business.phone.trim()) lines.push(business.phone.trim());
  return lines.filter(Boolean);
}

function gstTitle(invoice: BillInvoice): string {
  return invoice.document_type === 'bill_of_supply' ? g.billOfSupplyUpper : g.taxInvoiceUpper;
}

/** The SAC code once ("SAC 996331") when every line shares one. */
function sacOnce(invoice: BillInvoice): string | null {
  const codes = [...new Set(invoice.lines.map((l) => l.sac_code).filter(Boolean))];
  return codes.length === 1 ? g.sac(codes[0] as string) : null;
}

/** The WhatsApp text of a GST document, in the order a tax invoice reads: seller, title, number and
 * date, items, taxable value, CGST, SGST, total, SAC, and the composition wording on a bill of supply. */
function buildGstBillLines(business: BillBusiness, invoice: BillInvoice): string[] {
  const lines = [
    ...gstHeader(business, invoice),
    gstTitle(invoice),
    `Number: ${invoice.gst_number}`,
    `Date: ${billDate(invoice.sale_date)}`,
    ...orderLines(invoice),
  ];
  for (const line of invoice.lines) {
    lines.push(line.name);
    lines.push(`${quantity(line.quantity)} × ${money(line.rate)} = ${money(line.amount)}`);
  }
  for (const group of invoice.tax_summary ?? []) {
    const rate = String(Number(group.rate) / 2);
    lines.push(`${g.taxableValue}: ${money(group.taxable)}`);
    lines.push(`${g.cgst(rate)}: ${money(group.cgst)}`);
    lines.push(`${g.sgst(rate)}: ${money(group.sgst)}`);
  }
  lines.push(`Total: ${money(invoice.total)}`);
  const sac = sacOnce(invoice);
  if (sac) lines.push(sac);
  if (invoice.document_type === 'bill_of_supply') {
    lines.push(invoice.legal_note || g.compositionNote);
  }
  lines.push(...paymentLines(invoice));
  lines.push('Thank you.');
  return lines;
}

export function buildBillLines(business: BillBusiness, invoice: BillInvoice): string[] {
  if (isGst(invoice)) return buildGstBillLines(business, invoice);
  const lines = [
    ...headerLines(business),
    `Invoice: ${invoice.number}`,
    `Date: ${billDate(invoice.sale_date)}`,
    ...orderLines(invoice),
  ];
  for (const line of invoice.lines) {
    lines.push(line.name);
    lines.push(`${quantity(line.quantity)} × ${money(line.rate)} = ${money(line.amount)}`);
  }
  if (chargedTax(invoice)) {
    lines.push(`Subtotal: ${money(invoice.subtotal)}`);
    lines.push(`${taxLabel(invoice)}: ${money(invoice.tax_amount)}`);
  }
  lines.push(`Total: ${money(invoice.total)}`);
  lines.push(...paymentLines(invoice));
  lines.push('Thank you.');
  return lines;
}

export function buildBillText(business: BillBusiness, invoice: BillInvoice): string {
  return buildBillLines(business, invoice).join('\n');
}

/** The same bill as structured parts, for the A5/A4 printed document (print.ts). Same words and
 * numbers as the WhatsApp text and the roll receipt; only the layout differs. */
export type BillDocument = {
  header: string[];
  title: string | null;
  meta: string[];
  rows: { name: string; quantity: string; rate: string; amount: string }[];
  totals: { label: string; value: string; strong?: boolean }[];
  notes: string[];
  payment: string[];
};

export function buildBillDocument(business: BillBusiness, invoice: BillInvoice): BillDocument {
  const gst = isGst(invoice);
  const rows = invoice.lines.map((line) => ({
    name: line.name,
    quantity: quantity(line.quantity),
    rate: money(line.rate),
    amount: money(line.amount),
  }));
  const totals: BillDocument['totals'] = [];
  const notes: string[] = [];
  if (gst) {
    for (const group of invoice.tax_summary ?? []) {
      const rate = String(Number(group.rate) / 2);
      totals.push({ label: g.taxableValue, value: money(group.taxable) });
      totals.push({ label: g.cgst(rate), value: money(group.cgst) });
      totals.push({ label: g.sgst(rate), value: money(group.sgst) });
    }
    const sac = sacOnce(invoice);
    if (sac) notes.push(sac);
    if (invoice.document_type === 'bill_of_supply') {
      notes.push(invoice.legal_note || g.compositionNote);
    }
  } else if (chargedTax(invoice)) {
    totals.push({ label: 'Subtotal', value: money(invoice.subtotal) });
    totals.push({ label: taxLabel(invoice), value: money(invoice.tax_amount) });
  }
  totals.push({ label: 'Total', value: money(invoice.total), strong: true });
  return {
    header: gst ? gstHeader(business, invoice) : headerLines(business),
    title: gst ? gstTitle(invoice) : null,
    meta: [
      gst ? `Number: ${invoice.gst_number}` : `Invoice: ${invoice.number}`,
      `Date: ${billDate(invoice.sale_date)}`,
      ...orderLines(invoice),
    ],
    rows,
    totals,
    notes,
    payment: paymentLines(invoice, true),
  };
}

/** Greedy word wrap; a single word longer than `width` is cut. */
function wrap(text: string, width: number): string[] {
  const out: string[] = [];
  let current = '';
  for (const word of text.split(/\s+/).filter(Boolean)) {
    const piece = word.length > width ? word.slice(0, width) : word;
    if (!current) current = piece;
    else if (current.length + 1 + piece.length <= width) current += ` ${piece}`;
    else {
      out.push(current);
      current = piece;
    }
  }
  if (current) out.push(current);
  return out;
}

function center(text: string, width: number): string {
  const pad = Math.max(0, Math.floor((width - text.length) / 2));
  return ' '.repeat(pad) + text;
}

function leftRight(left: string, right: string, width: number): string {
  const gap = Math.max(1, width - left.length - right.length);
  return left + ' '.repeat(gap) + right;
}

/** The receipt as fixed-width lines (default 32 columns, about 58mm), for a monospace print. */
export function buildReceiptLines(
  business: BillBusiness,
  invoice: BillInvoice,
  width = 32,
): string[] {
  if (isGst(invoice)) return buildGstReceiptLines(business, invoice, width);
  const rule = '-'.repeat(width);
  const lines: string[] = [];
  const header = headerLines(business);
  header.forEach((text, index) => {
    for (const row of wrap(text, width))
      lines.push(index === 0 ? center(row, width) : center(row, width));
  });
  lines.push(rule);
  lines.push(`Invoice: ${invoice.number}`);
  lines.push(`Date: ${billDate(invoice.sale_date)}`);
  lines.push(...orderLines(invoice, width));
  lines.push(rule);
  for (const line of invoice.lines) {
    for (const row of wrap(line.name, width)) lines.push(row);
    lines.push(
      leftRight(`${quantity(line.quantity)} × ${money(line.rate)}`, money(line.amount), width),
    );
  }
  lines.push(rule);
  if (chargedTax(invoice)) {
    lines.push(leftRight('Subtotal', money(invoice.subtotal), width));
    lines.push(leftRight(taxLabel(invoice), money(invoice.tax_amount), width));
  }
  lines.push(leftRight('TOTAL', money(invoice.total), width));
  lines.push(rule);
  for (const text of paymentLines(invoice, true)) {
    for (const row of wrap(text, width)) lines.push(row);
  }
  lines.push(center('Thank you.', width));
  return lines;
}

/** The 58mm print of a GST document: the same content and order as the WhatsApp text. */
function buildGstReceiptLines(
  business: BillBusiness,
  invoice: BillInvoice,
  width: number,
): string[] {
  const rule = '-'.repeat(width);
  const lines: string[] = [];
  for (const text of gstHeader(business, invoice)) {
    for (const row of wrap(text, width)) lines.push(center(row, width));
  }
  lines.push(rule);
  lines.push(center(gstTitle(invoice), width));
  lines.push(`Number: ${invoice.gst_number}`);
  lines.push(`Date: ${billDate(invoice.sale_date)}`);
  lines.push(...orderLines(invoice, width));
  lines.push(rule);
  for (const line of invoice.lines) {
    for (const row of wrap(line.name, width)) lines.push(row);
    lines.push(
      leftRight(`${quantity(line.quantity)} × ${money(line.rate)}`, money(line.amount), width),
    );
  }
  lines.push(rule);
  for (const group of invoice.tax_summary ?? []) {
    const rate = String(Number(group.rate) / 2);
    lines.push(leftRight(g.taxableValue, money(group.taxable), width));
    lines.push(leftRight(g.cgst(rate), money(group.cgst), width));
    lines.push(leftRight(g.sgst(rate), money(group.sgst), width));
  }
  lines.push(leftRight('TOTAL', money(invoice.total), width));
  lines.push(rule);
  const sac = sacOnce(invoice);
  if (sac) lines.push(sac);
  if (invoice.document_type === 'bill_of_supply') {
    for (const row of wrap(invoice.legal_note || g.compositionNote, width)) lines.push(row);
  }
  for (const text of paymentLines(invoice, true)) {
    for (const row of wrap(text, width)) lines.push(row);
  }
  lines.push(center('Thank you.', width));
  return lines;
}
