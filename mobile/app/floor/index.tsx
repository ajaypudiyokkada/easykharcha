import { Redirect, useFocusEffect, useRouter } from 'expo-router';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Pressable,
  ScrollView,
  StyleSheet,
  useWindowDimensions,
  View,
} from 'react-native';

import { ApiError } from '../../src/api/client';
import type { DashArea, DashOrder, DashTable, FloorDashboard } from '../../src/api/floorDashboard';
import { useAuth } from '../../src/auth/AuthContext';
import { can } from '../../src/auth/permissions';
import { formatRupees } from '../../src/format';
import { OrderSheet } from '../../src/floor/OrderSheet';
import { CounterCard, TableCard } from '../../src/floor/TableCard';
import { setFloorOpen, setReadyFromFloor } from '../../src/kitchen/floorStore';
import { useAppVisible } from '../../src/kitchen/useAppVisible';
import { contentWidthFor } from '../../src/orders/orderLayout';
import { strings } from '../../src/strings';
import { colours, fonts, radii, spacing } from '../../src/theme/tokens';
import { AppShell, Banner, Body, Button, Heading, NoAccess, Screen, Small } from '../../src/ui';
import { MIN_TOUCH_TARGET, WORK_MAX_WIDTH } from '../../src/ui/constants';

const s = strings.floorBoard;
const REFRESH_MS = 10000;
const TICK_MS = 60000;

type Selected = { kind: 'table'; id: number } | { kind: 'counter'; id: number } | null;

function updatedText(receivedAt: number | null, now: number): string {
  const seconds = receivedAt === null ? 0 : Math.max(0, Math.round((now - receivedAt) / 1000));
  if (seconds < 10) return strings.kitchen.justNow;
  if (seconds < 60) return strings.kitchen.secondsAgo(seconds);
  return strings.kitchen.minutesAgo(Math.round(seconds / 60));
}

const GAP = spacing.sm;
const WIDE_CARD = 184;
const MIN_CARD = 150;

/** One area's tables. The grid is measured, never wider than the screen: on a laptop the tables sit in
 * their grid cells with the cards sized to fit; when the area has more columns than fit (or on a phone)
 * the same tables flow in rows of 2 (3 on a wide phone), in their grid order. */
function AreaBoard({
  area,
  maxCols,
  wide,
  receivedAt,
  now,
  onTable,
}: {
  area: DashArea;
  /** The most columns in any area: every area's cards share the one width that fits that many. */
  maxCols: number;
  wide: boolean;
  receivedAt: number | null;
  now: number;
  onTable: (table: DashTable) => void;
}) {
  const [width, setWidth] = useState(0);
  if (area.tables.length === 0) {
    return <Body style={styles.muted}>{s.emptyArea}</Body>;
  }
  const maxRow = Math.max(...area.tables.map((t) => t.row));
  const cols = Math.max(...area.tables.map((t) => t.col)) + 1;
  const card = (table: DashTable) => (
    <TableCard table={table} receivedAt={receivedAt} now={now} onPress={() => onTable(table)} />
  );
  // On a laptop every card is the same width in every area; an area with more columns than fit
  // flows onto more rows instead. A phone shares the row between 2 (or 3) cards.
  // A laptop: one card width for every area, as wide as fits the widest area (never above
  // WIDE_CARD, never below MIN_CARD). A phone shares the row between 2 (or 3) cards.
  let cardWidth = 0;
  if (width > 0) {
    if (wide) {
      const fits = Math.floor((width - GAP * (maxCols - 1)) / maxCols);
      cardWidth = Math.max(MIN_CARD, Math.min(WIDE_CARD, fits));
    } else {
      const perRow = width >= 480 ? 3 : 2;
      cardWidth = Math.floor((width - GAP * (perRow - 1)) / perRow);
    }
  }
  const positional = wide && width > 0 && cols * cardWidth + GAP * (cols - 1) <= width;
  const at = new Map(area.tables.map((t) => [`${t.row}:${t.col}`, t]));
  return (
    <View onLayout={(e) => setWidth(Math.floor(e.nativeEvent.layout.width))} style={styles.board}>
      {width === 0 ? null : positional ? (
        Array.from({ length: maxRow + 1 }, (_, r) => {
          const cells = Array.from({ length: cols }, (_, c) => at.get(`${r}:${c}`));
          if (cells.every((cell) => !cell)) return null;
          return (
            <View key={r} style={styles.gridRow}>
              {cells.map((table, c) => (
                <View key={c} style={{ width: cardWidth }}>
                  {table ? card(table) : null}
                </View>
              ))}
            </View>
          );
        })
      ) : (
        <View style={styles.flowRow}>
          {[...area.tables]
            .sort((a, b) => a.row - b.row || a.col - b.col)
            .map((table) => (
              <View key={table.id} style={{ width: cardWidth }}>
                {card(table)}
              </View>
            ))}
        </View>
      )}
    </View>
  );
}

export default function FloorScreen() {
  const router = useRouter();
  const { width: windowWidth } = useWindowDimensions();
  const { status, user, businesses, authedFetch } = useAuth();
  const business = businesses[0];
  const permissions = business?.permissions ?? [];
  const allowed = can(permissions, 'floor.view');
  const canOrder = can(permissions, 'orders.open');
  const visible = useAppVisible();

  const [focused, setFocused] = useState(false);
  const [data, setData] = useState<FloorDashboard | null>(null);
  const [receivedAt, setReceivedAt] = useState<number | null>(null);
  const [problem, setProblem] = useState<'offline' | 'off' | 'failed' | null>(null);
  const [now, setNow] = useState(Date.now());
  const [tab, setTab] = useState<number | 'all'>('all');
  const [selected, setSelected] = useState<Selected>(null);
  const businessId = business?.id;

  useFocusEffect(
    useCallback(() => {
      setFocused(true);
      setFloorOpen(true);
      return () => {
        setFocused(false);
        setFloorOpen(false);
      };
    }, []),
  );

  const load = useCallback(async () => {
    if (!businessId) return;
    try {
      const res = await authedFetch<FloorDashboard>(`/businesses/${businessId}/floor/dashboard/`);
      setData(res);
      setReceivedAt(Date.now());
      setProblem(null);
      setReadyFromFloor(res.summary.ready_to_serve, res.summary.running_orders);
    } catch (err) {
      if (err instanceof ApiError && err.code === 'KITCHEN_OFF') {
        setProblem('off');
        setData(null);
      } else if (err instanceof ApiError && err.kind === 'server' && (err.status ?? 0) < 500) {
        setProblem('failed');
      } else {
        setProblem(data ? 'offline' : 'failed');
      }
    }
  }, [authedFetch, businessId, data]);

  const loadRef = useRef(load);
  loadRef.current = load;

  // Refresh every 10 seconds while the screen is showing, and straight away when it comes back.
  const active = focused && visible;
  useEffect(() => {
    if (!active || !allowed) return;
    void loadRef.current();
    const refresh = setInterval(() => void loadRef.current(), REFRESH_MS);
    const tick = setInterval(() => setNow(Date.now()), TICK_MS);
    return () => {
      clearInterval(refresh);
      clearInterval(tick);
    };
  }, [active, allowed]);

  if (status === 'bootstrapping') {
    return (
      <View style={styles.loading}>
        <ActivityIndicator color={colours.primary} />
      </View>
    );
  }
  if (status === 'signedOut' || !user) return <Redirect href="/login" />;
  if (!business || !allowed) {
    return (
      <AppShell active="floor">
        <Screen>
          <NoAccess />
        </Screen>
      </AppShell>
    );
  }

  const wide = contentWidthFor(windowWidth) >= 600;
  const areas = data?.areas ?? [];
  const shown = tab === 'all' ? areas : areas.filter((a) => a.id === tab);
  const summary = data?.summary;
  const maxCols = Math.max(1, ...areas.flatMap((a) => a.tables.map((t) => t.col + 1)));

  const allTables = areas.flatMap((a) => a.tables);
  const selectedOrders: DashOrder[] =
    selected?.kind === 'table'
      ? (allTables.find((t) => t.id === selected.id)?.orders ?? [])
      : selected?.kind === 'counter'
        ? (data?.counter ?? []).filter((o) => o.id === selected.id)
        : [];
  const selectedTitle =
    selected?.kind === 'table'
      ? (allTables.find((t) => t.id === selected.id)?.name ?? '')
      : (selectedOrders[0]?.label ?? strings.order.defaultLabel);

  function openTable(table: DashTable) {
    if (table.orders.length === 0) {
      if (canOrder) router.push(`/orders/new?table=${table.id}&returnTo=floor`);
      return;
    }
    setSelected({ kind: 'table', id: table.id });
  }

  return (
    <AppShell active="floor">
      <Screen maxWidth={WORK_MAX_WIDTH}>
        <View style={styles.page}>
          <View style={styles.top}>
            <View style={styles.flex}>
              <Heading level={1}>{strings.floor.title}</Heading>
              {summary ? (
                <Small style={styles.muted}>
                  {s.summary(
                    summary.tables_busy,
                    summary.tables_total,
                    formatRupees(summary.running_total),
                    summary.ready_to_serve,
                  )}
                </Small>
              ) : null}
              <Small style={styles.muted}>{`${s.updated} ${updatedText(receivedAt, now)}`}</Small>
              {canOrder ? <Small style={styles.muted}>{s.freeHintHeader}</Small> : null}
            </View>
            {canOrder ? (
              <View style={styles.newOrder}>
                <Button
                  label={strings.openOrder.newOrder}
                  variant="primary"
                  onPress={() => router.push('/orders/new?returnTo=floor')}
                />
              </View>
            ) : null}
          </View>

          {problem === 'offline' ? <Banner kind="warning">{s.offline}</Banner> : null}
          {problem === 'off' ? <Banner kind="error">{s.off}</Banner> : null}
          {problem === 'failed' && !data ? (
            <View style={styles.gap}>
              <Banner kind="error">{s.loadFailed}</Banner>
              <Button label={s.retry} variant="outline" onPress={() => void load()} />
            </View>
          ) : null}

          {data && data.counter.length > 0 ? (
            <View style={styles.gap}>
              <Small style={styles.sectionLabel}>{s.counterTitle}</Small>
              <ScrollView horizontal showsHorizontalScrollIndicator={false}>
                <View style={styles.strip}>
                  {data.counter.map((order) => (
                    <CounterCard
                      key={order.id}
                      order={order}
                      receivedAt={receivedAt}
                      now={now}
                      onPress={() => setSelected({ kind: 'counter', id: order.id })}
                    />
                  ))}
                </View>
              </ScrollView>
            </View>
          ) : null}

          {data && areas.length === 0 && data.counter.length === 0 ? (
            <Body style={styles.muted}>{s.noAreas}</Body>
          ) : null}

          {areas.length > 0 ? (
            <ScrollView horizontal showsHorizontalScrollIndicator={false}>
              <View style={styles.tabs}>
                {(['all', ...areas.map((a) => a.id)] as (number | 'all')[]).map((key) => (
                  <Pressable
                    key={key}
                    accessibilityRole="tab"
                    accessibilityState={{ selected: tab === key }}
                    onPress={() => setTab(key)}
                    style={[styles.tab, tab === key ? styles.tabOn : null]}
                  >
                    <Small style={tab === key ? styles.tabTextOn : styles.tabText}>
                      {key === 'all' ? s.all : (areas.find((a) => a.id === key)?.name ?? '')}
                    </Small>
                  </Pressable>
                ))}
              </View>
            </ScrollView>
          ) : null}

          {shown.map((area) => (
            <View key={area.id} style={styles.gap}>
              {tab === 'all' && areas.length > 1 ? (
                <Small style={styles.sectionLabel}>{area.name}</Small>
              ) : null}
              <AreaBoard
                area={area}
                maxCols={maxCols}
                wide={wide}
                receivedAt={receivedAt}
                now={now}
                onTable={openTable}
              />
            </View>
          ))}
        </View>
      </Screen>

      <OrderSheet
        title={selectedTitle}
        orders={selectedOrders}
        receivedAt={receivedAt}
        now={now}
        onClose={() => setSelected(null)}
        onChanged={() => void load()}
      />
    </AppShell>
  );
}

/** Rows sit this far apart so a token pill on one card never touches the card below it. */
const ROW_GAP = spacing.xl;
const PILL_ROOM = spacing.lg;

const styles = StyleSheet.create({
  loading: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colours.background,
  },
  page: { gap: spacing.md },
  top: { flexDirection: 'row', alignItems: 'flex-start', gap: spacing.md },
  flex: { flex: 1, minWidth: 0 },
  newOrder: { width: 160 },
  muted: { color: colours.muted },
  gap: { gap: spacing.sm },
  sectionLabel: { color: colours.muted, fontFamily: fonts.bodyExtraBold },
  strip: { flexDirection: 'row', gap: spacing.sm, paddingBottom: PILL_ROOM },
  tabs: { flexDirection: 'row', gap: spacing.sm },
  tab: {
    minHeight: MIN_TOUCH_TARGET,
    justifyContent: 'center',
    paddingHorizontal: spacing.lg,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.pill,
    backgroundColor: colours.card,
  },
  tabOn: { backgroundColor: colours.primary, borderColor: colours.primary },
  tabText: { color: colours.text, fontFamily: fonts.bodyExtraBold },
  tabTextOn: { color: colours.card, fontFamily: fonts.bodyExtraBold },
  board: { width: '100%', gap: ROW_GAP, paddingBottom: PILL_ROOM },
  flowRow: { flexDirection: 'row', flexWrap: 'wrap', columnGap: spacing.sm, rowGap: ROW_GAP },
  gridRow: { flexDirection: 'row', gap: spacing.sm },
});
