/** Client GST maths, matching the server (backend/invoices/service.py): each of CGST and SGST is
 * taxable x rate / 2 / 100, rounded half-up to 2 decimals; the total is taxable + CGST + SGST. All in
 * paise. The server is the judge; this only previews the totals. */

import { parseScaled } from './money';

export type GstSplit = { taxable: number; half: number; tax: number; total: number };

/** `ratePercent` is the server's text, e.g. "5.00". */
export function gstSplit(taxablePaise: number, ratePercent: string): GstSplit {
  const rateHundredths = parseScaled(ratePercent, 2) ?? 0;
  // taxable x (rate / 100) / 2 / 100, in integers: taxable x rateHundredths / 20000.
  const half = Math.floor((taxablePaise * rateHundredths * 2 + 20000) / 40000);
  return { taxable: taxablePaise, half, tax: half * 2, total: taxablePaise + half * 2 };
}
