import { Platform } from 'react-native';

import type { BillDocument } from './billText';

const ROOT_ID = 'ek-print-root';
const STYLE_ID = 'ek-print-style';

/** The Kitchen slip prints on a roll; the Bill on a roll or on a sheet. */
export type SlipSize = '58' | '80';
export type BillSize = '58' | '80' | 'a5' | 'a4';
export type PrintSize = BillSize;

/** Characters per line on a roll: about 32 at 58 mm and 48 at 80 mm. The printable width is 48 mm
 * (58 mm roll) or 72 mm (80 mm roll), so a character is 1.5 mm wide on both: Courier New is 0.6em
 * wide, which makes the type 9.4px on both rolls. */
export const ROLL_COLUMNS: Record<'58' | '80', number> = { '58': 32, '80': 48 };
const ROLL_WIDTH: Record<'58' | '80', string> = { '58': '48mm', '80': '72mm' };

/** Type sizes in px, shared with the preview so what you see is what prints. The kitchen items are
 * larger than the receipt text but still short lines like "1 × Chicken Biryani" fit on one line. */
export const PRINT_FONT = 9.4;
export const SLIP_ITEM_FONT = 12;
export const SLIP_LABEL_FONT = 16;
export const SLIP_TOKEN_FONT = 48;
export const MONO = "'Courier New',Courier,monospace";

const isRoll = (size: PrintSize): size is '58' | '80' => size === '58' || size === '80';

/** The print rules for one print. The receipt box is invisible on screen; when printing, everything
 * else on the page is hidden and only the receipt prints. A roll gets `@page` set to the roll width
 * with automatic height and a 2 mm margin, so nothing is scaled to A4. */
function printCss(size: PrintSize): string {
  const base = `
#${ROOT_ID}{display:none}
@media print{
  body > *:not(#${ROOT_ID}){display:none !important}
  #${ROOT_ID}{display:block !important;margin:0;padding:0;color:#000;background:#fff}`;
  if (!isRoll(size)) {
    const margin = size === 'a4' ? '15mm' : '10mm';
    const font = size === 'a4' ? 13 : 11;
    return `${base}
  @page{size:${size.toUpperCase()};margin:${margin}}
  #${ROOT_ID}{width:auto;font-family:Arial,Helvetica,sans-serif;font-size:${font}px;line-height:1.4}
  #${ROOT_ID} .biz{font-size:${font + 7}px;font-weight:700}
  #${ROOT_ID} .head{margin-bottom:8px}
  #${ROOT_ID} .title{font-size:${font + 3}px;font-weight:700;letter-spacing:1px;margin:10px 0 4px}
  #${ROOT_ID} .meta{display:flex;gap:24px;flex-wrap:wrap;margin-bottom:10px}
  #${ROOT_ID} table{width:100%;border-collapse:collapse}
  #${ROOT_ID} th,#${ROOT_ID} td{border-bottom:1px solid #000;padding:5px 6px;vertical-align:top;word-break:break-word}
  #${ROOT_ID} th{text-align:left;border-top:1px solid #000;border-bottom:1px solid #000}
  #${ROOT_ID} .num{text-align:right;white-space:nowrap}
  #${ROOT_ID} table.totals{width:55%;margin-left:45%;margin-top:8px}
  #${ROOT_ID} table.totals td{border:0;padding:3px 6px}
  #${ROOT_ID} table.totals tr.grand td{border-top:2px solid #000;font-weight:700;font-size:${font + 2}px}
  #${ROOT_ID} .note{margin-top:8px}
  #${ROOT_ID} .thanks{margin-top:16px;text-align:center}
}`;
  }
  const width = ROLL_WIDTH[size];
  const slip = `#${ROOT_ID}.slip`;
  return `${base}
  @page{size:${size}mm auto;margin:2mm}
  #${ROOT_ID}{width:${width};font-family:${MONO};font-size:${PRINT_FONT}px;line-height:1.35;white-space:pre-wrap;overflow-wrap:anywhere}
  ${slip}{white-space:normal;line-height:1.3}
  ${slip} .biz{font-size:${PRINT_FONT}px;text-align:center}
  ${slip} .tok{font-family:Arial,Helvetica,sans-serif;font-size:${SLIP_TOKEN_FONT}px;font-weight:700;text-align:center;line-height:1.1}
  ${slip} .lbl{font-size:${SLIP_LABEL_FONT}px;font-weight:700;text-align:center;overflow-wrap:anywhere}
  ${slip} .meta{font-size:${PRINT_FONT}px;text-align:center;margin:2px 0}
  ${slip} .type{font-size:${SLIP_ITEM_FONT}px;font-weight:700;text-align:center}
  ${slip} .addon{font-size:${SLIP_ITEM_FONT}px;font-weight:700;text-align:center;border:2px solid #000;margin:3px 0}
  ${slip} .item{display:flex;gap:0.6ch;font-size:${SLIP_ITEM_FONT}px;font-weight:700;margin-top:4px}
  ${slip} .item .q{flex:none;white-space:nowrap}
  ${slip} .item .n{flex:1;min-width:0;overflow-wrap:anywhere}
  ${slip} .note{font-size:${PRINT_FONT + 1}px;padding-left:2ch;overflow-wrap:anywhere}
  ${slip} hr{border:0;border-top:1px dashed #000;margin:4px 0}
}`;
}

const canPrint = () =>
  Platform.OS === 'web' && typeof document !== 'undefined' && typeof window !== 'undefined';

/** The print-only box, emptied and ready, with the rules for `size` in place. */
function freshRoot(size: PrintSize, className: string): HTMLElement {
  let style = document.getElementById(STYLE_ID);
  if (!style) {
    style = document.createElement('style');
    style.id = STYLE_ID;
    document.head.appendChild(style);
  }
  style.textContent = printCss(size);
  let root = document.getElementById(ROOT_ID);
  if (!root) {
    root = document.createElement('div');
    root.id = ROOT_ID;
    document.body.appendChild(root);
  }
  root.textContent = '';
  root.className = className;
  return root;
}

function add(root: HTMLElement, tag: string, cls: string, text: string): HTMLElement {
  const el = document.createElement(tag);
  if (cls) el.className = cls;
  el.textContent = text;
  root.appendChild(el);
  return el;
}

/** Fills the print-only box with fixed-width `lines` and opens the browser's print dialog (which
 * also offers Save as PDF). Web only; returns false anywhere else. No printer integration. */
export function printReceipt(lines: string[], size: '58' | '80' = '80'): boolean {
  if (!canPrint()) return false;
  freshRoot(size, '').textContent = lines.join('\n');
  window.print();
  return true;
}

export type SlipData = {
  business: string;
  token: string;
  label: string;
  time: string;
  typeText: string;
  addonText: string | null;
  items: { quantity: string; name: string; note: string }[];
};

/** The kitchen slip: the same print-only box, sized for the chosen roll (no prices). Built with DOM
 * nodes, never HTML strings, so an item name can never inject markup. Web only. */
export function printSlip(slip: SlipData, size: SlipSize = '80'): boolean {
  if (!canPrint()) return false;
  const root = freshRoot(size, 'slip');
  add(root, 'div', 'biz', slip.business);
  add(root, 'div', 'tok', slip.token);
  if (slip.label) add(root, 'div', 'lbl', slip.label);
  add(root, 'div', 'meta', slip.time);
  add(root, 'div', 'type', slip.typeText);
  if (slip.addonText) add(root, 'div', 'addon', slip.addonText);
  root.appendChild(document.createElement('hr'));
  for (const item of slip.items) {
    const line = add(root, 'div', 'item', '');
    add(line, 'span', 'q', `${item.quantity} ×`);
    add(line, 'span', 'n', item.name);
    if (item.note) add(root, 'div', 'note', item.note);
  }
  window.print();
  return true;
}

/** The Bill as a proper document on A5 or A4: business, bill number and date, an items table,
 * the tax and total lines, and the payment. The same content as the roll receipt, laid out for a
 * sheet. DOM nodes only. Web only. */
export function printBillDocument(doc: BillDocument, size: 'a5' | 'a4'): boolean {
  if (!canPrint()) return false;
  const root = freshRoot(size, 'doc');
  const head = add(root, 'div', 'head', '');
  doc.header.forEach((text, index) => add(head, 'div', index === 0 ? 'biz' : '', text));
  if (doc.title) add(root, 'div', 'title', doc.title);
  const meta = add(root, 'div', 'meta', '');
  for (const text of doc.meta) add(meta, 'div', '', text);

  const table = document.createElement('table');
  const headRow = document.createElement('tr');
  for (const [label, cls] of [
    ['Item', ''],
    ['Qty', 'num'],
    ['Rate', 'num'],
    ['Amount', 'num'],
  ]) {
    add(headRow, 'th', cls, label);
  }
  table.appendChild(headRow);
  for (const row of doc.rows) {
    const tr = document.createElement('tr');
    add(tr, 'td', '', row.name);
    add(tr, 'td', 'num', row.quantity);
    add(tr, 'td', 'num', row.rate);
    add(tr, 'td', 'num', row.amount);
    table.appendChild(tr);
  }
  root.appendChild(table);

  const totals = document.createElement('table');
  totals.className = 'totals';
  for (const row of doc.totals) {
    const tr = document.createElement('tr');
    if (row.strong) tr.className = 'grand';
    add(tr, 'td', '', row.label);
    add(tr, 'td', 'num', row.value);
    totals.appendChild(tr);
  }
  root.appendChild(totals);

  for (const text of doc.notes) add(root, 'div', 'note', text);
  for (const text of doc.payment) add(root, 'div', 'note', text);
  add(root, 'div', 'thanks', 'Thank you.');
  window.print();
  return true;
}
