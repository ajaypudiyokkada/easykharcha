import { useRouter } from 'expo-router';
import React from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import type { RunningOrders } from '../api/orders';
import { formatDuration, formatRupees } from '../format';
import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Body, Button, Small } from '../ui';

const s = strings.openOrder;

type Props = {
  data: RunningOrders;
  /** Show the section even with nothing running (the laptop's side column is always there). */
  showEmpty?: boolean;
  canAdd: boolean;
  canBill: boolean;
};

/** The Sales screen's "Running orders": every open order with how long it has been open, how many
 * items and the running total, and its two quick buttons. Tapping a row opens the order. */
export function RunningOrdersList({ data, canAdd, canBill, showEmpty }: Props) {
  const router = useRouter();
  if (data.orders.length === 0) {
    if (!showEmpty) return null;
    return (
      <View style={styles.wrap}>
        <Small style={styles.heading}>{s.runningOrders}</Small>
        <Small style={styles.meta}>{s.noRunning}</Small>
      </View>
    );
  }
  return (
    <View style={styles.wrap}>
      <Small style={styles.heading}>{s.runningOrders}</Small>
      {data.orders.map((order) => (
        <View key={order.id} style={styles.row}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={`${order.label}, ${formatRupees(order.total)}`}
            onPress={() => router.push(`/orders/${order.id}`)}
            style={styles.main}
          >
            <Body style={styles.name}>{order.label || strings.order.defaultLabel}</Body>
            <Small style={styles.meta}>
              {[
                s.openFor(
                  Math.floor(order.open_seconds / 60),
                  formatDuration(Math.floor(order.open_seconds / 60)),
                ),
                s.runningItems(order.items_count),
                order.tokens_in_kitchen > 0 ? s.inKitchen(order.tokens_in_kitchen) : null,
              ]
                .filter(Boolean)
                .join(' · ')}
            </Small>
            <Body style={styles.name}>{formatRupees(order.total)}</Body>
          </Pressable>
          {canAdd || canBill ? (
            <View style={styles.buttons}>
              {canAdd ? (
                <Button
                  label={s.addItems}
                  variant="secondary"
                  onPress={() => router.push(`/orders/new?orderId=${order.id}`)}
                />
              ) : null}
              {canBill ? (
                <Button
                  label={s.billAndPay}
                  variant="primary"
                  onPress={() => router.push(`/orders/new?orderId=${order.id}&settle=1`)}
                />
              ) : null}
            </View>
          ) : null}
        </View>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { gap: spacing.sm },
  heading: { color: colours.muted, fontFamily: fonts.bodyExtraBold },
  row: {
    gap: spacing.sm,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    padding: spacing.md,
  },
  main: { gap: 2, minHeight: 44 },
  name: { fontFamily: fonts.bodyExtraBold },
  meta: { color: colours.muted },
  buttons: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
});
