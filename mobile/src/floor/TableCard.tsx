import React from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import type { DashOrder, DashTable } from '../api/floorDashboard';
import { formatRupees } from '../format';
import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Body, Icon, Small } from '../ui';
import { minutesOpen, STATE_STYLE } from './stateStyle';

const s = strings.floorBoard;

/** Every card is this tall, whatever its state; a counter card is this wide. */
export const CARD_HEIGHT = 100;
const COUNTER_WIDTH = 220;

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

/** "12m" under an hour, "2h 41m" above it. */
function duration(minutes: number): string {
  return minutes < 60
    ? s.durationMin(minutes)
    : s.durationHour(Math.floor(minutes / 60), minutes % 60);
}

/** The one-line summary of a card: time open, running total and item count, cut off with "…". */
function metaLine(orders: DashOrder[], receivedAt: number | null, now: number): string {
  const minutes = Math.max(...orders.map((o) => minutesOpen(o.open_seconds, receivedAt, now)));
  const total = orders.reduce((sum, o) => sum + Number(o.total), 0);
  const items = orders.reduce((sum, o) => sum + Number(o.items_count), 0);
  return [duration(minutes), formatRupees(total), s.items(String(items))].join(' · ');
}

/** The latest token still in the kitchen or waiting to be served, plus how many more are open. */
function tokenPill(orders: DashOrder[]): string | null {
  const open = orders.flatMap((o) => o.tokens).filter((t) => t.state !== 'delivered');
  if (open.length === 0) return null;
  const latest = open.reduce((a, b) => (b.id > a.id ? b : a));
  return open.length > 1 ? `${latest.display} +${open.length - 1}` : latest.display;
}

type FaceProps = {
  name: string;
  state: DashTable['state'];
  orders: DashOrder[];
  /** A free table's seats line, shown only when the seats are set. */
  seats?: number | null;
  round?: boolean;
  receivedAt: number | null;
  now: number;
  onPress: () => void;
  label: string;
  width?: number;
};

/** The one card every state uses: a fixed size with three lines (name, state, one summary line) and,
 * when a token is open, a small outlined pill sitting on the bottom border. */
function CardFace({
  name,
  state,
  orders,
  seats,
  round,
  receivedAt,
  now,
  onPress,
  label,
  width,
}: FaceProps) {
  const look = STATE_STYLE[state];
  const free = orders.length === 0;
  const pill = tokenPill(orders);
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={label}
      onPress={onPress}
      style={[
        styles.card,
        { borderColor: look.colour },
        free ? styles.free : null,
        round ? styles.round : null,
        width ? { width } : null,
      ]}
    >
      <Body numberOfLines={2} style={styles.name}>
        {name}
      </Body>
      <View style={styles.chipRow}>
        <StateChip state={state} />
        {round ? (
          <View
            accessible
            accessibilityLabel={strings.floorSetup.shapes.round}
            style={styles.roundBadge}
          />
        ) : null}
      </View>
      {free ? (
        // A free table is the same on every card: name, "Free", and the seats only if they are set.
        seats ? (
          <Small numberOfLines={1} style={styles.meta}>
            {strings.floorSetup.seatsText(seats)}
          </Small>
        ) : null
      ) : (
        <Small numberOfLines={1} ellipsizeMode="tail" style={styles.meta}>
          {metaLine(orders, receivedAt, now)}
        </Small>
      )}
      {pill ? (
        <View pointerEvents="none" style={styles.pillWrap}>
          <View style={[styles.pill, { borderColor: look.colour }]}>
            <Small numberOfLines={1} style={[styles.pillText, { color: look.colour }]}>
              {pill}
            </Small>
          </View>
        </View>
      ) : null}
    </Pressable>
  );
}

/** One table on the floor: a fixed-size card with its name, its state (label and icon, plus a colour
 * edge) and, when busy, one line of time open, running total and item count. Open tokens show as a
 * pill on the bottom border. Two orders on a table share the one card. */
export function TableCard({ table, receivedAt, now, onPress }: Props) {
  return (
    <CardFace
      name={table.name}
      state={table.state}
      orders={table.orders}
      seats={table.seats}
      round={table.shape === 'round'}
      receivedAt={receivedAt}
      now={now}
      onPress={onPress}
      label={`${table.name}, ${s.states[table.state]}`}
    />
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
  return (
    <CardFace
      name={order.label || strings.order.defaultLabel}
      state={order.state}
      orders={[order]}
      receivedAt={receivedAt}
      now={now}
      onPress={onPress}
      label={`${order.label}, ${s.states[order.state]}`}
      width={COUNTER_WIDTH}
    />
  );
}

const PILL_HEIGHT = 22;

const styles = StyleSheet.create({
  card: {
    // One fixed size for every state; the grid decides the width. Nothing inside may grow it.
    flexGrow: 0,
    alignSelf: 'stretch',
    height: CARD_HEIGHT,
    gap: spacing.xs,
    padding: spacing.sm,
    borderWidth: 2,
    borderLeftWidth: 6,
    borderRadius: radii.md,
    backgroundColor: colours.card,
  },
  free: { backgroundColor: colours.background, borderStyle: 'dashed' },
  round: { borderRadius: radii.lg },
  chipRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  roundBadge: {
    width: 14,
    height: 14,
    borderRadius: 7,
    borderWidth: 2,
    borderColor: colours.muted,
  },
  name: { fontFamily: fonts.bodyExtraBold },
  chip: { flexDirection: 'row', alignItems: 'center', gap: 4 },
  chipText: { fontFamily: fonts.bodyExtraBold },
  meta: { color: colours.muted },
  // The pill sits on the bottom border, half over it and half outside, like a tag.
  pillWrap: {
    position: 'absolute',
    left: 0,
    right: 0,
    bottom: -(PILL_HEIGHT / 2) - 1,
    alignItems: 'center',
  },
  pill: {
    height: PILL_HEIGHT,
    justifyContent: 'center',
    paddingHorizontal: spacing.sm,
    borderWidth: 1.5,
    borderRadius: PILL_HEIGHT / 2,
    backgroundColor: colours.background,
  },
  pillText: { fontFamily: fonts.bodyExtraBold },
});
