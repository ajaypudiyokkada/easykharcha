import React, { useEffect, useState } from 'react';
import { StyleSheet } from 'react-native';

import type { Invoice } from '../api/invoices';
import { useAuth } from '../auth/AuthContext';
import { strings } from '../strings';
import { colours } from '../theme/tokens';
import { Small } from '../ui';

const s = strings.waBill;

type Status = NonNullable<Invoice['wa_status']>;

const POLL_MS = 4000;
const MAX_POLLS = 10;

/** One line saying where the automatic WhatsApp bill is. Nothing when none was asked for. While it is
 * still on its way (queued or sent) it re-reads the invoice every few seconds, a limited number of
 * times, so "sending…" turns into "sent ✓" and "delivered ✓✓" without leaving the screen. */
export function WaStatusLine({ invoice }: { invoice: Invoice }) {
  const { authedFetch, businesses } = useAuth();
  const businessId = businesses[0]?.id;
  const [status, setStatus] = useState<Status>(invoice.wa_status ?? '');
  useEffect(() => setStatus(invoice.wa_status ?? ''), [invoice.wa_status, invoice.id]);

  useEffect(() => {
    if (!businessId || (status !== 'queued' && status !== 'sent')) return;
    let polls = 0;
    const timer = setInterval(() => {
      polls += 1;
      authedFetch<Invoice>(`/businesses/${businessId}/invoices/${invoice.id}/`)
        .then((row) => setStatus(row.wa_status ?? ''))
        .catch(() => undefined);
      if (polls >= MAX_POLLS) clearInterval(timer);
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [authedFetch, businessId, invoice.id, status]);

  if (!status) return null;
  const text =
    status === 'queued'
      ? s.sending
      : status === 'sent'
        ? s.sent
        : status === 'delivered'
          ? s.delivered
          : status === 'read'
            ? s.read
            : s.failed;
  return (
    <Small style={status === 'failed' ? styles.failed : styles.ok} accessibilityRole="text">
      {text}
    </Small>
  );
}

const styles = StyleSheet.create({
  ok: { color: colours.success },
  failed: { color: colours.danger },
});
