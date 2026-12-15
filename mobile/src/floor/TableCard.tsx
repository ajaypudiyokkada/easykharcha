import React from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import type { DashOrder, DashTable } from '../api/floorDashboard';
import { formatRupees } from '../format';
import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Body, Icon, Small } from '../ui';
import { MIN_TOUCH_TARGET } from '../ui/constants';
import { minutesOpen, STATE_STYLE } from './stateStyle';

const s = strings.floorBoard;

type Props = {
  table: DashTable;
  receivedAt: number | null;
  now: number;
  onPress: () => void;
};

function StateChip({ state }: { state: DashTable['state'] }) {
  const look = STATE_STYLE[state];
  return (
    <View style={styles.chip}>
      <Icon name={look.icon} size={14} colour={look.colour} />
      <Small style={styles.chipText}>{s.states[state]}</Small>
    </View>
  );
}

function OrderLine({
  order,
  receivedAt,
  now,
}: {
  order: DashOrder;
  receivedAt: number | null;
  now: number;
}) {
  return (
    <View style={styles.order}>
      <Small style={styles.meta}>
        {[
          s.minutes(minutesOpen(order.open_seconds, receivedAt, now)),
          formatRupees(order.total),
          s.items(order.items_count),
        ].join(' · ')}
      </Small>
      <View style={styles.tokens}>
        {order.tokens.map((token) => (
          <Small key={token.id} style={styles.token}>
            {`${token.display} ${s.tokenState[token.state]}`}
          </Small>
        ))}
      </View>
    </View>
  );
}

/** One table on the floor: its name, its state (label and icon, plus a colour edge) and, when busy,
 * how long it has been open, the running total, the item count and the token chips. Two orders on a
 * table are stacked on the same card. */
export function TableCard({ table, receivedAt, now, onPress }: Props) {
  const look = STATE_STYLE[table.state];
  const label = `${table.name}, ${s.states[table.state]}`;
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      onPress={onPress}
      style={[
        styles.card,
        { borderColor: look.colour },
        table.state === 'free' ? styles.free : null,
        table.shape === 'round' ? styles.round : null,
      ]}
    >
      <View style={styles.head}>
        <Body style={styles.name} numberOfLines={1}>
          {table.name}
        </Body>
        <StateChip state={table.state} />
      </View>
      {table.orders.length === 0 ? (
        <Small style={styles.meta}>
          {table.seats ? strings.floorSetup.seatsText(table.seats) : s.freeHint}
        </Small>
      ) : (
        table.orders
          .slice(0, 2)
          .map((order) => (
            <OrderLine key={order.id} order={order} receivedAt={receivedAt} now={now} />
          ))
      )}
      {table.orders.length > 2 ? (
        <Small style={styles.meta}>{`+${table.orders.length - 2}`}</Small>
      ) : null}
    </Pressable>
  );
}

/** A counter, takeaway or delivery order, on the strip above the areas. */
export function CounterCard({
  order,
  receivedAt,
  now,
  onPress,
}: {
  order: DashOrder;
  receivedAt: number | null;
  now: number;
  onPress: () => void;
}) {
  const look = STATE_STYLE[order.state];
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={`${order.label}, ${s.states[order.state]}`}
      onPress={onPress}
      style={[styles.card, styles.counter, { borderColor: look.colour }]}
    >
      <View style={styles.head}>
        <Body style={styles.name} numberOfLines={1}>
          {order.label || strings.order.defaultLabel}
        </Body>
        <StateChip state={order.state} />
      </View>
      <OrderLine order={order} receivedAt={receivedAt} now={now} />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  card: {
    flexGrow: 1,
    minHeight: MIN_TOUCH_TARGET * 2,
    gap: spacing.xs,
    padding: spacing.sm,
    borderWidth: 2,
    borderLeftWidth: 6,
    borderRadius: radii.md,
    backgroundColor: colours.card,
  },
  free: { backgroundColor: colours.background, borderStyle: 'dashed' },
  round: { borderRadius: radii.lg },
  counter: { width: 220, flexGrow: 0 },
  head: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 4 },
  name: { fontFamily: fonts.bodyExtraBold, flexShrink: 1 },
  chip: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  chipText: { fontFamily: fonts.bodyExtraBold },
  order: { gap: 2 },
  meta: { color: colours.muted },
  tokens: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  token: { fontFamily: fonts.bodyExtraBold },
});
