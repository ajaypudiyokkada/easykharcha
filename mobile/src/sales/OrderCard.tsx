import React, { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import type { SaleOrder } from '../api/sales';
import { formatDateTime, formatRupees, formatSoldQty } from '../format';
import { formatPaise as formatRupeesPaise } from '../invoices/money';
import { modeLabel } from '../invoices/PaymentPicker';
import { linesSummary, paise } from '../invoices/splitPayment';
import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { TokenChips } from '../orders/TokenChips';
import { Body, Button, Icon, Small } from '../ui';

const s = strings.sales;

type Props = {
  order: SaleOrder;
  timezone: string;
  /** Manual entries only, and only when the person may delete. Invoices never show a delete. */
  canDelete: boolean;
  /** Orders add-on is on: show the order's label and token chips. */
  showTokens?: boolean;
  onOpenInvoice: (invoiceId: number | string) => void;
  onDelete: (order: SaleOrder) => void;
};

/** One order on the Sales screen, drawn like a Recent invoices card: label, time, total, chips,
 * then a tap-to-expand list of what was sold. */
export function OrderCard({
  order,
  timezone,
  canDelete,
  showTokens,
  onOpenInvoice,
  onDelete,
}: Props) {
  const [open, setOpen] = useState(false);
  const isInvoice = order.kind === 'invoice';
  const paid = order.payment_status === 'paid';
  const noProof =
    isInvoice && paid && order.payment_mode !== 'cash' && !order.payment_proof_attached;
  const il = strings.importInvoice.list;
  return (
    <View style={styles.card}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={`${order.label}, ${open ? s.hideItems : s.showItems}`}
        accessibilityState={{ expanded: open }}
        onPress={() => setOpen((v) => !v)}
        style={styles.head}
      >
        <View style={styles.rowTop}>
          <Body style={[styles.title, styles.flex]}>{order.label}</Body>
          <Body style={styles.title}>{formatRupees(order.total)}</Body>
          <Icon name={open ? 'chevronDown' : 'chevronRight'} size={18} colour={colours.muted} />
        </View>
        <View style={styles.chips}>
          <Small style={styles.muted}>{formatDateTime(order.time, timezone)}</Small>
          {order.document === 'tax_invoice' ? (
            <Chip text={strings.gstInvoice.taxInvoice} />
          ) : order.document === 'bill_of_supply' ? (
            <Chip text={strings.gstInvoice.billOfSupply} />
          ) : order.document === 'bill' ? (
            <Chip text={s.billChip} />
          ) : null}
          {order.source === 'imported' ? <Chip text={il.fromBill} /> : null}
          {order.source === 'created' ? <Chip text={il.createdHere} /> : null}
          {isInvoice ? (
            paid ? (
              <Chip
                text={`${strings.invoice.payment.paid} ${
                  (order.payments?.length ?? 0) > 1
                    ? linesSummary(order.payments ?? [], modeLabel, formatRupeesPaise)
                    : modeLabel(order.payment_mode ?? '')
                }`.trim()}
              />
            ) : order.payment_status === 'part_paid' ? (
              <Chip
                text={strings.invoice.payment.split.partPaidChip(
                  formatRupeesPaise(paise(order.balance_due ?? '0')),
                )}
                warn
              />
            ) : order.payment_status === 'on_tab' ? (
              <Chip text={strings.tabs.onTab} warn />
            ) : (
              <Chip text={strings.invoice.payment.unpaid} warn />
            )
          ) : null}
          {noProof ? <Chip text={s.noProof} warn /> : null}
          <Small style={styles.muted}>{s.itemsCount(order.items.length)}</Small>
        </View>
        {showTokens && order.order_id ? (
          <>
            {order.order_label ? (
              <Small style={styles.muted}>{strings.orderBits.orderLine(order.order_label)}</Small>
            ) : null}
            <TokenChips tokens={order.tokens ?? []} />
          </>
        ) : null}
      </Pressable>

      {open ? (
        <View style={styles.items}>
          {order.items.map((item, index) => (
            <View key={`${item.name}-${index}`} style={styles.itemRow}>
              <Body style={styles.flex}>
                {`${item.name} x ${formatSoldQty(item.quantity)} · ${formatRupees(item.amount)}`}
              </Body>
            </View>
          ))}
          {isInvoice ? (
            <Button
              label={s.openInvoice}
              variant="secondary"
              onPress={() => onOpenInvoice(order.id as number)}
            />
          ) : canDelete ? (
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={s.deleteEntry}
              style={styles.deleteRow}
              onPress={() => onDelete(order)}
            >
              <Icon name="delete" size={18} colour={colours.danger} />
              <Body style={styles.deleteText}>{s.deleteEntry}</Body>
            </Pressable>
          ) : null}
        </View>
      ) : null}
    </View>
  );
}

function Chip({ text, warn }: { text: string; warn?: boolean }) {
  return (
    <View style={[styles.pill, warn ? styles.pillWarn : styles.pillActive]}>
      <Small style={warn ? styles.pillWarnText : styles.pillActiveText}>{text}</Small>
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.lg,
    backgroundColor: colours.card,
    overflow: 'hidden',
  },
  head: { padding: spacing.md, gap: spacing.xs, minHeight: 60 },
  flex: { flex: 1, minWidth: 0 },
  rowTop: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  chips: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: spacing.sm },
  title: { fontFamily: fonts.bodyExtraBold },
  muted: { color: colours.muted },
  pill: {
    minHeight: 24,
    justifyContent: 'center',
    paddingHorizontal: spacing.sm,
    borderRadius: radii.pill,
  },
  pillActive: { backgroundColor: colours.mint },
  pillActiveText: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  pillWarn: { backgroundColor: colours.background, borderWidth: 1, borderColor: colours.warning },
  pillWarnText: { color: colours.warning, fontFamily: fonts.bodyExtraBold },
  items: {
    gap: spacing.sm,
    padding: spacing.md,
    borderTopWidth: 1,
    borderTopColor: colours.mint,
  },
  itemRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  deleteRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    minHeight: 44,
  },
  deleteText: { color: colours.danger, fontFamily: fonts.bodyExtraBold },
});
