import { Platform } from 'react-native';

const ROOT_ID = 'ek-print-root';
const STYLE_ID = 'ek-print-style';

/** Print rules: the receipt box is invisible on screen; when printing, everything else on the page
 * is hidden and only the receipt (about 58mm wide, monospace) prints. */
const PRINT_CSS = `
#${ROOT_ID}{display:none}
@media print{
  @page{size:58mm auto;margin:2mm}
  body > *:not(#${ROOT_ID}){display:none !important}
  #${ROOT_ID}{display:block !important;width:54mm;margin:0;padding:0;color:#000;background:#fff;
    font-family:'Courier New',Courier,monospace;font-size:11px;line-height:1.35;white-space:pre}
  #${ROOT_ID}.slip{white-space:normal;font-family:Arial,Helvetica,sans-serif;font-size:14px;line-height:1.25}
  #${ROOT_ID}.slip .biz{font-size:10px;text-align:center}
  #${ROOT_ID}.slip .tok{font-size:44px;font-weight:700;text-align:center;line-height:1.1}
  #${ROOT_ID}.slip .lbl{font-size:20px;font-weight:700;text-align:center;word-break:break-word}
  #${ROOT_ID}.slip .meta{font-size:12px;text-align:center;margin:2px 0}
  #${ROOT_ID}.slip .type{font-size:15px;font-weight:700;text-align:center}
  #${ROOT_ID}.slip .addon{font-size:16px;font-weight:700;text-align:center;border:2px solid #000;margin:3px 0}
  #${ROOT_ID}.slip .item{font-size:18px;font-weight:700;margin-top:4px;word-break:break-word}
  #${ROOT_ID}.slip .note{font-size:13px;word-break:break-word}
  #${ROOT_ID}.slip hr{border:0;border-top:1px dashed #000;margin:4px 0}
}`;

/** Fills a print-only receipt box with `lines` and opens the browser's print dialog (which also
 * offers Save as PDF). Web only; returns false anywhere else. No printer integration. */
export function printReceipt(lines: string[]): boolean {
  if (Platform.OS !== 'web' || typeof document === 'undefined' || typeof window === 'undefined') {
    return false;
  }
  if (!document.getElementById(STYLE_ID)) {
    const style = document.createElement('style');
    style.id = STYLE_ID;
    style.textContent = PRINT_CSS;
    document.head.appendChild(style);
  }
  let root = document.getElementById(ROOT_ID);
  if (!root) {
    root = document.createElement('div');
    root.id = ROOT_ID;
    document.body.appendChild(root);
  }
  root.className = '';
  root.textContent = lines.join('\n');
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

/** The kitchen slip: the same print-only box, sized for a 58mm roll (no prices). Built with DOM
 * nodes, never HTML strings, so an item name can never inject markup. Web only. */
export function printSlip(slip: SlipData): boolean {
  if (Platform.OS !== 'web' || typeof document === 'undefined' || typeof window === 'undefined') {
    return false;
  }
  if (!document.getElementById(STYLE_ID)) {
    const style = document.createElement('style');
    style.id = STYLE_ID;
    style.textContent = PRINT_CSS;
    document.head.appendChild(style);
  }
  let root = document.getElementById(ROOT_ID);
  if (!root) {
    root = document.createElement('div');
    root.id = ROOT_ID;
    document.body.appendChild(root);
  }
  root.textContent = '';
  root.className = 'slip';
  const add = (cls: string, text: string) => {
    const el = document.createElement('div');
    el.className = cls;
    el.textContent = text;
    root!.appendChild(el);
  };
  add('biz', slip.business);
  add('tok', slip.token);
  if (slip.label) add('lbl', slip.label);
  add('meta', slip.time);
  add('type', slip.typeText);
  if (slip.addonText) add('addon', slip.addonText);
  root.appendChild(document.createElement('hr'));
  for (const item of slip.items) {
    add('item', `${item.quantity} × ${item.name}`);
    if (item.note) add('note', item.note);
  }
  window.print();
  return true;
}
