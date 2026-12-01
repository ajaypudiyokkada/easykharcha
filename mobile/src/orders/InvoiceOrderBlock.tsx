import React, { useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { ApiError } from '../api/client';
import type { Invoice } from '../api/invoices';
import { useAuth } from '../auth/AuthContext';
import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Banner, Body, Button } from '../ui';
import { TokenChip } from './TokenChips';
import { useSlipPrinter } from './useSlipPrinter';

const s = strings.orderBits;

/** Invoice detail: "Order: Table 4", the order's token chips, "Reprint slip" per token for anyone
 * who can open the invoice, and (Owner and Manager) "Close token" on a Preparing token and "Reopen
 * token" on a Ready or Delivered one. Only drawn when the invoice has an order. */
export function InvoiceOrderBlock({
  invoice,
  canManageTokens,
  onChanged,
}: {
  invoice: Invoice;
  canManageTokens: boolean;
  onChanged: () => void;
}) {
  const { authedFetch, businesses } = useAuth();
  const businessId = businesses[0]?.id;
  const printSlip = useSlipPrinter();
  const [busy, setBusy] = useState<number | null>(null);
  const [error, setError] = useState<string | null>(null);

  if (!invoice.order_id) return null;
  const orderId = invoice.order_id;

  async function act(tokenId: number, action: 'close' | 'reopen') {
    setBusy(tokenId);
    setError(null);
    try {
      await authedFetch(`/businesses/${businessId}/kitchen/tokens/${tokenId}/${action}/`, {
        method: 'POST',
      });
      onChanged();
    } catch (err) {
      setError(
        err instanceof ApiError && err.kind === 'server' && (err.status ?? 500) < 500
          ? err.message
          : s.tokenActionFailed,
      );
    } finally {
      setBusy(null);
    }
  }

  async function reprint(tokenId: number) {
    setBusy(tokenId);
    setError(await printSlip(orderId, tokenId));
    setBusy(null);
  }

  return (
    <View style={styles.card}>
      {invoice.order_label ? (
        <Body style={styles.title}>{s.orderLine(invoice.order_label)}</Body>
      ) : null}
      {error ? <Banner kind="error">{error}</Banner> : null}
      {(invoice.tokens ?? []).map((token) => (
        <View key={token.id} style={styles.tokenRow}>
          <TokenChip token={token} />
          <View style={styles.actions}>
            <Button
              label={s.reprintSlip}
              variant="secondary"
              onPress={() => void reprint(token.id)}
              disabled={busy === token.id}
            />
            {canManageTokens && token.status === 'open' ? (
              <Button
                label={s.closeToken}
                variant="secondary"
                onPress={() => void act(token.id, 'close')}
                disabled={busy === token.id}
              />
            ) : null}
            {canManageTokens && token.status === 'closed' ? (
              <Button
                label={s.reopenToken}
                variant="secondary"
                onPress={() => void act(token.id, 'reopen')}
                disabled={busy === token.id}
              />
            ) : null}
          </View>
        </View>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.lg,
    padding: spacing.md,
    gap: spacing.sm,
    backgroundColor: colours.card,
  },
  title: { fontFamily: fonts.bodyExtraBold },
  tokenRow: { gap: spacing.xs },
  actions: { gap: spacing.xs },
});
