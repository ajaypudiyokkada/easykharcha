/** The ONE GSTIN rule for the whole app (mirrored by backend/businesses/gst.py). Format only: we never
 * ask the GST portal. Trimmed and upper-cased; 15 characters: 2 digits, 5 letters, 4 digits, a letter,
 * a 1-9/A-Z character, "Z", then a check character; the first two digits a valid state or UT code; and
 * the checksum character must be right. */

const FORMAT = /^[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][1-9A-Z]Z[0-9A-Z]$/;
const ALPHABET = '0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ';
const STATE_CODES = new Set<string>([
  ...Array.from({ length: 38 }, (_, i) => String(i + 1).padStart(2, '0')),
  '97',
  '99',
]);

export function gstinCheckChar(first14: string): string {
  let total = 0;
  for (let i = 0; i < first14.length; i += 1) {
    const product = ALPHABET.indexOf(first14[i]) * (i % 2 ? 2 : 1);
    total += Math.floor(product / 36) + (product % 36);
  }
  return ALPHABET[(36 - (total % 36)) % 36];
}

/** What a GSTIN field holds while typing: upper-case, no spaces, at most 15 characters. */
export function sanitizeGstinInput(raw: string): string {
  return raw
    .toUpperCase()
    .replace(/[^0-9A-Z]/g, '')
    .slice(0, 15);
}

/** The trimmed, upper-case GSTIN, or null when it is not valid. */
export function cleanGstin(raw: string): string | null {
  const value = raw.trim().toUpperCase();
  if (!FORMAT.test(value) || !STATE_CODES.has(value.slice(0, 2))) return null;
  return gstinCheckChar(value.slice(0, 14)) === value[14] ? value : null;
}
