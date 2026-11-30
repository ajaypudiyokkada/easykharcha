/** The ONE phone and email rule for the whole app (mirrored by backend/accounts/contact.py).
 *
 * Mobile: Indian, digits only. Spaces, dashes and brackets are stripped and a leading +91, 91 (on 12
 * digits) or 0 (on 11 digits) is dropped, so "+91 98450 12345" is 9845012345. Exactly 10 digits, the
 * first 6 to 9. Email: trimmed, no spaces, exactly one @, a dot in the domain, at most 254 characters,
 * saved in lower case. The server stays the judge. */

const MOBILE = /^[6-9][0-9]{9}$/;
const EMAIL_LOCAL = /^[^\s@]+$/;
const EMAIL_DOMAIN = /^[^\s@.]+(\.[^\s@.]+)+$/;
export const EMAIL_MAX = 254;

function stripPrefix(raw: string): string {
  let digits = raw.replace(/[\s\-()]/g, '');
  if (digits.startsWith('+91')) digits = digits.slice(3);
  else if (digits.length === 12 && digits.startsWith('91')) digits = digits.slice(2);
  else if (digits.length === 11 && digits.startsWith('0')) digits = digits.slice(1);
  return digits;
}

/** What a mobile field holds while typing or after a paste: digits only, a +91 / 91 / 0 prefix
 * dropped, at most 10 digits. */
export function sanitizeMobileInput(raw: string): string {
  return stripPrefix(raw)
    .replace(/[^0-9]/g, '')
    .slice(0, 10);
}

/** The 10 digits, or null when `raw` is not a valid Indian mobile number. */
export function cleanMobile(raw: string): string | null {
  const digits = stripPrefix(raw);
  return MOBILE.test(digits) ? digits : null;
}

/** The trimmed, lower-case address, or null when it is not valid. */
export function cleanEmail(raw: string): string | null {
  const value = raw.trim().toLowerCase();
  if (!value || value.length > EMAIL_MAX) return null;
  const parts = value.split('@');
  if (parts.length !== 2) return null;
  return EMAIL_LOCAL.test(parts[0]) && EMAIL_DOMAIN.test(parts[1]) ? value : null;
}
