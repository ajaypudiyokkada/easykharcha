import { Redirect, useFocusEffect, useRouter } from 'expo-router';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';

import { ApiError } from '../../src/api/client';
import type { FloorOrder, FloorResponse, FloorTokenState } from '../../src/api/floor';
import { useAuth } from '../../src/auth/AuthContext';
import { can } from '../../src/auth/permissions';
import { formatRupees } from '../../src/format';
import { refreshFloorCount, setFloorOpen, setReadyFromFloor } from '../../src/kitchen/floorStore';
import { useMinWidth } from '../../src/hooks/useMinWidth';
import { useAppVisible } from '../../src/kitchen/useAppVisible';
import { strings } from '../../src/strings';
import { colours, fonts, radii, spacing, type } from '../../src/theme/tokens';
import {
  AppShell,
  Banner,
  Body,
  Button,
  Heading,
  Icon,
  NoAccess,
  Screen,
  Small,
} from '../../src/ui';
import { MIN_TOUCH_TARGET, NAV_SIDE_BREAKPOINT } from '../../src/ui/constants';

const s = strings.floor;
const REFRESH_MS = 5000;
const TICK_MS = 60000;
const BAR_MS = 6000;
const FLOOR_MAX_WIDTH = 900;

type Bar = { text: string; undo?: { ids: number[] } };

function updatedText(receivedAt: number | null, now: number): string {
  const seconds = receivedAt === null ? 0 : Math.max(0, Math.round((now - receivedAt) / 1000));
  if (seconds < 10) return strings.kitchen.justNow;
  if (seconds < 60) return strings.kitchen.secondsAgo(seconds);
  return strings.kitchen.minutesAgo(Math.round(seconds / 60));
}

export default function FloorScreen() {
  const router = useRouter();
  const { status, user, businesses, authedFetch } = useAuth();
  const business = businesses[0];
  const allowed = can(business?.permissions ?? [], 'floor.view');
  const canDeliver = can(business?.permissions ?? [], 'orders.deliver');
  const visible = useAppVisible();
  const isWide = useMinWidth(NAV_SIDE_BREAKPOINT);

  const [focused, setFocused] = useState(false);
  const [data, setData] = useState<FloorResponse | null>(null);
  const [receivedAt, setReceivedAt] = useState<number | null>(null);
  const [problem, setProblem] = useState<'offline' | 'off' | 'failed' | null>(null);
  const [hidden, setHidden] = useState<Set<number>>(new Set());
  const [cardErrors, setCardErrors] = useState<Record<number, string>>({});
  const [bar, setBar] = useState<Bar | null>(null);
  const [showHandedOver, setShowHandedOver] = useState(false);
  const [now, setNow] = useState(Date.now());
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
      const res = await authedFetch<FloorResponse>(`/businesses/${businessId}/floor/`);
      setData(res);
      setReceivedAt(Date.now());
      setProblem(null);
      // An order we hid is no longer "ready" on the server: forget it.
      const stillReady = new Set(res.orders.filter((o) => o.group === 'ready').map((o) => o.id));
      setHidden((current) => new Set([...current].filter((id) => stillReady.has(id))));
      setReadyFromFloor(
        res.orders.reduce((n, o) => n + o.tokens.filter((t) => t.status === 'ready').length, 0),
      );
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

  useEffect(() => {
    if (!bar) return;
    const timer = setTimeout(() => setBar(null), BAR_MS);
    return () => clearTimeout(timer);
  }, [bar]);

  if (status === 'bootstrapping') {
    return (
      <View style={styles.loading}>
        <ActivityIndicator color={colours.primary} />
      </View>
    );
  }
  if (status === 'signedOut' || !user) {
    return <Redirect href="/login" />;
  }
  if (!business || !allowed) {
    return (
      <AppShell active="floor">
        <Screen>
          <NoAccess />
        </Screen>
      </AppShell>
    );
  }
  const bid = business.id;

  function unhide(id: number) {
    setHidden((current) => {
      const next = new Set(current);
      next.delete(id);
      return next;
    });
  }

  async function deliver(order: FloorOrder) {
    const readyTokens = order.tokens.filter((t) => t.status === 'ready');
    if (readyTokens.length === 0) return;
    setHidden((current) => new Set(current).add(order.id));
    setCardErrors((current) => {
      const { [order.id]: _drop, ...rest } = current;
      return rest;
    });
    const done: number[] = [];
    let alreadyBy: string | null = null;
    let alreadySeen = false;
    try {
      for (const token of readyTokens) {
        const result = await authedFetch<FloorTokenState>(
          `/businesses/${bid}/floor/tokens/${token.id}/deliver/`,
          { method: 'POST' },
        );
        if (result.already_delivered) {
          alreadySeen = true;
          alreadyBy = result.delivered_by_name;
        } else {
          done.push(token.id);
        }
      }
      if (done.length === 0 && alreadySeen) {
        setBar({ text: alreadyBy ? s.alreadyDoneBy(alreadyBy) : s.alreadyDone });
      } else {
        const names = readyTokens.map((t) => t.display).join(', ');
        setBar({
          text: s.deliveredMessage(names, order.order_type !== 'dine_in'),
          undo: { ids: done },
        });
      }
    } catch (err) {
      // Anything delivered before the failure stays; the card comes back for the rest.
      unhide(order.id);
      setCardErrors((current) => ({
        ...current,
        [order.id]:
          err instanceof ApiError && err.kind === 'server' && err.status === 400
            ? err.message
            : s.deliverFailed,
      }));
    }
    void load();
    void refreshFloorCount(bid, authedFetch);
  }

  async function undo(ids: number[]) {
    setBar(null);
    try {
      for (const id of ids) {
        await authedFetch(`/businesses/${bid}/floor/tokens/${id}/undeliver/`, { method: 'POST' });
      }
    } catch {
      setBar({ text: s.undoFailed });
    }
    void load();
    void refreshFloorCount(bid, authedFetch);
  }

  const orders = data?.orders ?? [];
  const ready = orders.filter((o) => o.group === 'ready' && !hidden.has(o.id));
  const preparing = orders.filter((o) => o.group === 'preparing');
  const handedOver = orders.filter((o) => o.group === 'delivered');
  const readyTokenCount = ready.reduce(
    (n, o) => n + o.tokens.filter((t) => t.status === 'ready').length,
    0,
  );
  const serverNow = data ? Date.parse(data.server_time) : 0;
  const elapsed = receivedAt === null ? 0 : now - receivedAt;
  const minutesSince = (iso: string) =>
    Math.max(0, Math.floor((serverNow + elapsed - Date.parse(iso)) / 60000));
  const nothing = data !== null && ready.length + preparing.length + handedOver.length === 0;

  const renderCard = (order: FloorOrder) => (
    <OrderCard
      key={order.id}
      order={order}
      minutes={minutesSince(order.created_at)}
      canDeliver={canDeliver}
      error={cardErrors[order.id]}
      onDeliver={() => void deliver(order)}
    />
  );

  return (
    <AppShell active="floor">
      <Screen maxWidth={FLOOR_MAX_WIDTH}>
        <View style={styles.page}>
          <View>
            <Heading level={1}>{s.title}</Heading>
            <Small style={styles.muted}>
              {s.summary(readyTokenCount, updatedText(receivedAt, now))}
            </Small>
          </View>

          {can(business?.permissions ?? [], 'orders.open') ? (
            <Button
              label={strings.openOrder.newOrder}
              variant="primary"
              onPress={() => router.push('/orders/new')}
            />
          ) : null}

          {problem === 'offline' ? <Banner kind="warning">{s.offline}</Banner> : null}
          {problem === 'off' ? <Banner kind="error">{s.off}</Banner> : null}
          {problem === 'failed' && !data ? (
            <View style={styles.gap}>
              <Banner kind="error">{s.loadFailed}</Banner>
              <Button label={s.retry} variant="secondary" onPress={() => void load()} />
            </View>
          ) : null}

          {nothing ? (
            <View style={styles.empty}>
              <Icon name="floor" size={40} colour={colours.primary} />
              <Heading level={3}>{s.emptyTitle}</Heading>
              <Small style={styles.muted}>{s.emptyBody}</Small>
            </View>
          ) : null}

          {ready.length > 0 ? (
            <View style={styles.gap}>
              <Heading level={3}>{s.groupReady}</Heading>
              {ready.map(renderCard)}
            </View>
          ) : null}

          {preparing.length > 0 ? (
            <View style={styles.gap}>
              <Heading level={3}>{s.groupPreparing}</Heading>
              {preparing.map(renderCard)}
            </View>
          ) : null}

          {handedOver.length > 0 ? (
            <View style={styles.gap}>
              <Pressable
                accessibilityRole="button"
                onPress={() => setShowHandedOver((v) => !v)}
                style={styles.groupToggle}
              >
                <Heading level={3}>{s.groupHandedOver}</Heading>
                <Small style={styles.linkText}>
                  {showHandedOver ? s.hideHandedOver : s.showHandedOver(handedOver.length)}
                </Small>
              </Pressable>
              {showHandedOver ? handedOver.map(renderCard) : null}
            </View>
          ) : null}
        </View>
      </Screen>

      {bar ? (
        <View style={[styles.bar, isWide ? null : styles.barAbovePhoneNav]}>
          <Body style={styles.barText}>{bar.text}</Body>
          {bar.undo && bar.undo.ids.length > 0 ? (
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={s.undo}
              onPress={() => void undo(bar.undo!.ids)}
              style={styles.undoBtn}
            >
              <Body style={styles.undoText}>{s.undo}</Body>
            </Pressable>
          ) : null}
        </View>
      ) : null}
    </AppShell>
  );
}

function OrderCard({
  order,
  minutes,
  canDeliver,
  error,
  onDeliver,
}: {
  order: FloorOrder;
  minutes: number;
  canDeliver: boolean;
  error?: string;
  onDeliver: () => void;
}) {
  const isReady = order.group === 'ready';
  const label = order.order_type === 'dine_in' ? s.delivered : s.handedOver;
  const statusText =
    order.group === 'ready'
      ? s.statusReady
      : order.group === 'preparing'
        ? s.statusPreparing
        : order.order_type === 'dine_in'
          ? s.statusDelivered
          : s.statusHandedOver;
  const statusColour =
    order.group === 'ready'
      ? colours.success
      : order.group === 'preparing'
        ? colours.warning
        : colours.muted;
  return (
    <View style={[styles.card, isReady ? styles.cardReady : null]}>
      {/* Plain content, no tap action: Floor is for delivery, never a way into the billing pages. */}
      <View style={styles.cardBody}>
        <View style={styles.cardTop}>
          <Body style={styles.tokens}>{order.tokens.map((t) => t.display).join(' · ')}</Body>
          <View style={[styles.status, { borderColor: statusColour }]}>
            <Small style={[styles.statusText, { color: statusColour }]}>{statusText}</Small>
          </View>
        </View>
        <Body style={styles.label} numberOfLines={2}>
          {order.label}
        </Body>
        <View style={styles.metaRow}>
          <View style={styles.chip}>
            <Small style={styles.chipText}>{s.types[order.order_type]}</Small>
          </View>
          <Small style={styles.muted}>{s.waiting(minutes)}</Small>
          <Small style={styles.muted}>{formatRupees(order.total)}</Small>
        </View>
      </View>
      {error ? <Small style={styles.errorText}>{error}</Small> : null}
      {isReady && canDeliver ? (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={`${label} ${order.label}`}
          onPress={onDeliver}
          style={styles.deliverBtn}
        >
          <Body style={styles.deliverText}>{label}</Body>
        </Pressable>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  loading: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colours.background,
  },
  page: { gap: spacing.lg },
  gap: { gap: spacing.sm },
  muted: { color: colours.muted },
  empty: { alignItems: 'center', gap: spacing.sm, paddingVertical: spacing.xxl },
  groupToggle: {
    minHeight: MIN_TOUCH_TARGET,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  linkText: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  card: {
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.lg,
    padding: spacing.md,
    gap: spacing.sm,
    backgroundColor: colours.card,
  },
  cardReady: { borderColor: colours.success, backgroundColor: colours.mint },
  cardBody: { gap: spacing.sm },
  cardTop: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between', gap: 8 },
  tokens: { fontFamily: fonts.headingBold, fontSize: type.xl },
  status: {
    borderWidth: 2,
    borderRadius: radii.pill,
    paddingHorizontal: spacing.sm,
    minHeight: 32,
    justifyContent: 'center',
  },
  statusText: { fontFamily: fonts.bodyExtraBold },
  label: { fontFamily: fonts.bodyExtraBold, fontSize: type.lg },
  metaRow: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: spacing.sm },
  chip: {
    minHeight: 28,
    justifyContent: 'center',
    paddingHorizontal: spacing.sm,
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
  },
  chipText: { fontFamily: fonts.bodyExtraBold, color: colours.text },
  errorText: { color: colours.danger, fontFamily: fonts.bodyExtraBold },
  deliverBtn: {
    minHeight: 56,
    borderRadius: radii.md,
    backgroundColor: colours.primary,
    alignItems: 'center',
    justifyContent: 'center',
  },
  deliverText: { color: colours.card, fontFamily: fonts.headingBold, fontSize: type.lg },
  // On a phone the bottom tab bar sits at the foot of the screen: lift the message above it.
  barAbovePhoneNav: { bottom: spacing.lg + 64 },
  bar: {
    position: 'absolute',
    left: spacing.lg,
    right: spacing.lg,
    bottom: spacing.lg,
    minHeight: 56,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.md,
    paddingHorizontal: spacing.lg,
    borderRadius: radii.md,
    backgroundColor: colours.text,
  },
  barText: { color: colours.card, fontFamily: fonts.bodyExtraBold, flex: 1 },
  undoBtn: {
    minHeight: MIN_TOUCH_TARGET,
    minWidth: MIN_TOUCH_TARGET,
    justifyContent: 'center',
    paddingHorizontal: spacing.sm,
  },
  undoText: { color: colours.mint, fontFamily: fonts.headingBold, fontSize: type.md },
});
