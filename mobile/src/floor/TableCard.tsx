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
  /** A phone: a smaller card with just the name, state, total and time. */
  compact?: boolean;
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
export function TableCard({ table, receivedAt, now, onPress, compact }: Props) {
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
        compact ? styles.compactCard : null,
        compact && table.state === 'free' ? styles.compactFree : null,
        table.shape === 'round' ? styles.round : null,
      ]}
    >
      <Body style={styles.name}>{table.name}</Body>
      <View style={styles.chipRow}>
        <StateChip state={table.state} />
        {table.shape === 'round' ? (
          <View
            accessible
            accessibilityLabel={strings.floorSetup.shapes.round}
            style={styles.roundBadge}
          />
        ) : null}
      </View>
      {compact ? (
        table.orders.length > 0 ? (
          <Small style={styles.meta}>
            {[
              formatRupees(table.orders.reduce((sum, o) => sum + Number(o.total), 0)),
              s.minutes(
                Math.max(...table.orders.map((o) => minutesOpen(o.open_seconds, receivedAt, now))),
              ),
            ].join(' · ')}
          </Small>
        ) : null
      ) : table.orders.length === 0 ? (
        // A free table is the same on every card: name, "Free", and the seats only if they are set.
        table.seats ? (
          <Small style={styles.meta}>{strings.floorSetup.seatsText(table.seats)}</Small>
        ) : null
      ) : (
        table.orders
          .slice(0, 2)
          .map((order) => (
            <OrderLine key={order.id} order={order} receivedAt={receivedAt} now={now} />
          ))
      )}
      {!compact && table.orders.length > 2 ? (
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
      <Body style={styles.name}>{order.label || strings.order.defaultLabel}</Body>
      <View style={styles.chipRow}>
        <StateChip state={order.state} />
      </View>
      <OrderLine order={order} receivedAt={receivedAt} now={now} />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  card: {
    // A fixed-size card: the grid decides its width, so a lone table never stretches.
    flexGrow: 0,
    alignSelf: 'stretch',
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
  compactCard: { minHeight: MIN_TOUCH_TARGET * 1.5, padding: spacing.xs },
  compactFree: { minHeight: MIN_TOUCH_TARGET },
  chipRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  roundBadge: {
    width: 14,
    height: 14,
    borderRadius: 7,
    borderWidth: 2,
    borderColor: colours.muted,
  },
  counter: { width: 220, flexGrow: 0 },
  name: { fontFamily: fonts.bodyExtraBold },
  chip: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  chipText: { fontFamily: fonts.bodyExtraBold },
  order: { gap: 2 },
  meta: { color: colours.muted },
  tokens: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  token: { fontFamily: fonts.bodyExtraBold },
});
