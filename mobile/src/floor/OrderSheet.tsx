import { useRouter } from 'expo-router';
import React, { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import type { DashItem, DashOrder } from '../api/floorDashboard';
import { useAuth } from '../auth/AuthContext';
import { can } from '../auth/permissions';
import { formatDuration, formatRupees, formatSoldQty } from '../format';
import { CancelSheet, type CancelChoice } from '../orders/CancelSheet';
import { usePrintRunningBill } from '../orders/usePrintRunningBill';
import { refusalMessage } from '../invoices/refusal';
import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Banner, Body, Button, Sheet, Small } from '../ui';
import { minutesOpen } from './stateStyle';

const s = strings.floorBoard;
const o = strings.openOrder;

type Props = {
  title: string;
  orders: DashOrder[];
  receivedAt: number | null;
  now: number;
  onClose: () => void;
  /** Reload the floor after something changed. */
  onChanged: () => void;
};

/** The sheet behind a busy table (or a counter order): each running order's items and their status,
 * the running total and the buttons the person is allowed to use. */
export function OrderSheet({ title, orders, receivedAt, now, onClose, onChanged }: Props) {
  const router = useRouter();
  const { authedFetch, businesses } = useAuth();
  const business = businesses[0];
  const permissions = business?.permissions ?? [];
  const canAdd = can(permissions, 'orders.open');
  const canDeliver = can(permissions, 'orders.deliver');
  const canSettle = can(permissions, 'orders.settle');
  const canCancel = can(permissions, 'orders.cancel');
  const printBill = usePrintRunningBill();
  const [message, setMessage] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState<DashOrder | null>(null);
  const [cancelItem, setCancelItem] = useState<{ order: DashOrder; item: DashItem } | null>(null);

  async function deliver(order: DashOrder) {
    setMessage(null);
    try {
      for (const token of order.tokens.filter((t) => t.state === 'ready')) {
        await authedFetch(`/businesses/${business!.id}/floor/tokens/${token.id}/deliver/`, {
          method: 'POST',
        });
      }
      onChanged();
    } catch {
      setMessage(s.deliverFailed);
    }
  }

  async function print(order: DashOrder) {
    setMessage(
      await printBill(order.id, {
        label: order.label,
        opened_at: order.opened_at,
        running_total: order.total,
        items: order.items.map((item) => ({
          name: item.name,
          quantity: item.quantity,
          rate: '',
          amount: item.amount,
          status: 'active',
        })),
      }),
    );
    onChanged();
  }

  async function confirmCancel(choice: CancelChoice): Promise<string | null> {
    if (!cancelling) return null;
    try {
      await authedFetch(`/businesses/${business!.id}/orders/${cancelling.id}/cancel/`, {
        method: 'POST',
        body: { reason: choice.reason, note: choice.note },
      });
      setCancelling(null);
      onChanged();
      onClose();
      return null;
    } catch (err) {
      return refusalMessage(err, '') ?? s.cancelFailed;
    }
  }

  async function confirmCancelItem(choice: CancelChoice): Promise<string | null> {
    if (!cancelItem) return null;
    try {
      await authedFetch(
        `/businesses/${business!.id}/orders/${cancelItem.order.id}/items/${cancelItem.item.id}/cancel/`,
        {
          method: 'POST',
          body: {
            reason: choice.reason,
            note: choice.note,
            ...(choice.quantity !== null ? { quantity: String(choice.quantity) } : {}),
          },
        },
      );
      setCancelItem(null);
      onChanged();
      return null;
    } catch (err) {
      return refusalMessage(err, '') ?? s.cancelFailed;
    }
  }

  return (
    <>
      <Sheet visible={orders.length > 0} onClose={onClose} title={title}>
        <View style={styles.gap}>
          {message ? <Banner kind="error">{message}</Banner> : null}
          {orders.length > 1 ? (
            <Small style={styles.muted}>{s.sheetOrders(orders.length)}</Small>
          ) : null}
          {orders.map((order, index) => {
            const anyReady = order.tokens.some((t) => t.state === 'ready');
            return (
              <View key={order.id} style={styles.order}>
                <View style={styles.row}>
                  <Body style={styles.bold}>
                    {orders.length > 1 ? s.orderN(index + 1) : order.label}
                  </Body>
                  <Body style={styles.bold}>{formatRupees(order.total)}</Body>
                </View>
                <Small style={styles.muted}>
                  {`${s.states[order.state]} · ${formatDuration(
                    minutesOpen(order.open_seconds, receivedAt, now),
                  )}`}
                </Small>
                {order.items.map((item, i) => (
                  // Two lines, so the name never gets squeezed: the name and amount, then the token
                  // status with "Cancel or reduce" on the right.
                  <View key={i} style={styles.itemBlock}>
                    <View style={styles.row}>
                      <Body style={styles.flex}>
                        {formatSoldQty(item.quantity)} × {item.name}
                      </Body>
                      <Body style={styles.bold}>{formatRupees(item.amount)}</Body>
                    </View>
                    <View style={styles.row}>
                      <Small style={[styles.muted, styles.flex]}>
                        {item.token_display && item.state
                          ? `${item.token_display} · ${s.tokenState[item.state]}`
                          : ''}
                      </Small>
                      {canCancel ? (
                        <Pressable
                          accessibilityRole="button"
                          accessibilityLabel={`${o.reduceItem} ${item.name}`}
                          onPress={() => setCancelItem({ order, item })}
                          style={styles.itemAction}
                        >
                          <Small style={styles.linkDanger}>{o.reduceItem}</Small>
                        </Pressable>
                      ) : null}
                    </View>
                  </View>
                ))}
                <View style={styles.buttons}>
                  {canAdd ? (
                    <Button
                      label={o.addItems}
                      variant="outline"
                      onPress={() => {
                        onClose();
                        router.push(`/orders/new?orderId=${order.id}&returnTo=floor`);
                      }}
                    />
                  ) : null}
                  {canDeliver && anyReady ? (
                    <Button
                      label={s.markDelivered}
                      variant="primary"
                      onPress={() => void deliver(order)}
                    />
                  ) : null}
                  <Button label={o.printBill} variant="outline" onPress={() => void print(order)} />
                  {canSettle ? (
                    <Button
                      label={o.billAndPay}
                      variant="primary"
                      onPress={() => {
                        onClose();
                        router.push(`/orders/new?orderId=${order.id}&settle=1`);
                      }}
                    />
                  ) : null}
                  {canCancel ? (
                    <Button
                      label={o.cancelOrder}
                      variant="danger"
                      onPress={() => setCancelling(order)}
                    />
                  ) : null}
                </View>
              </View>
            );
          })}
        </View>
      </Sheet>
      <CancelSheet
        visible={cancelItem !== null}
        title={cancelItem ? o.cancelItemTitle(cancelItem.item.name) : ''}
        maxQuantity={cancelItem ? Number(cancelItem.item.quantity) : null}
        confirmLabel={o.cancelItemConfirm}
        onClose={() => setCancelItem(null)}
        onConfirm={confirmCancelItem}
      />
      <CancelSheet
        visible={cancelling !== null}
        title={o.cancelOrderTitle}
        body={o.cancelOrderBody}
        confirmLabel={o.cancelOrderConfirm}
        onClose={() => setCancelling(null)}
        onConfirm={confirmCancel}
      />
    </>
  );
}

const styles = StyleSheet.create({
  gap: { gap: spacing.md },
  muted: { color: colours.muted },
  bold: { fontFamily: fonts.bodyExtraBold },
  flex: { flex: 1, minWidth: 0 },
  order: {
    gap: spacing.xs,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    padding: spacing.md,
  },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  buttons: { gap: spacing.sm, marginTop: spacing.sm },
  itemBlock: { gap: 0 },
  itemAction: { minHeight: 44, justifyContent: 'center' },
  linkDanger: { color: colours.danger, fontFamily: fonts.bodyExtraBold },
});
