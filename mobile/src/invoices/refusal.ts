import { ApiError } from '../api/client';
import { strings } from '../strings';

/**
 * Step 93: one place that turns a server REFUSAL (a 4xx) into a plain-words reason.
 * Returns null for a network failure, a timeout or a server error (5xx): those keep the generic
 * "Nothing was saved. Try again." message with a Try again button, because retrying can help.
 * A 4xx never gets a Try again button: the same request would be refused again until the
 * person fixes something.
 */
export function refusalMessage(err: unknown, fallbackPrefix: string): string | null {
  if (!(err instanceof ApiError)) return null;
  if (err.kind !== 'server' || err.status === undefined || err.status >= 500) return null;
  const r = strings.invoice.refusal;
  const fields = err.fieldErrors ?? {};
  if (err.status === 401 || err.status === 403) return r.permission;
  if (err.status === 429 || err.code === 'DAILY_LIMIT') return r.dailyLimit;
  if (fields.proof_id) return fields.proof_id;
  if (fields.sale_date) return r.futureDate;
  if (fields.subtotal || fields.tax_amount || fields.total) return r.totals;
  if (fields.lines || (err.rowErrors && err.rowErrors.length > 0)) return r.items;
  if (err.code === 'INVALID_IMAGE' || err.code === 'IMAGE_TOO_LARGE') return r.photo;
  return `${fallbackPrefix}: ${err.message}`;
}

/** Same body -> same key is safe; a changed body needs a new key. A cheap signature of the body. */
export function bodySignature(body: unknown): string {
  return JSON.stringify(body);
}

/**
 * For screens that load or save settings: a network problem says "check your internet" (the caller's
 * `networkText`), a server error (5xx) says it was our side, and a 4xx shows the server's own reason.
 * Nothing but a real network failure may ever blame the internet.
 */
export function failureMessage(
  err: unknown,
  networkText: string,
  serverText: string,
  fallbackPrefix: string,
): string {
  if (!(err instanceof ApiError)) return networkText;
  if (err.kind !== 'server') return networkText;
  if (err.status === undefined || err.status >= 500) return serverText;
  return refusalMessage(err, fallbackPrefix) ?? serverText;
}
