import { Redirect, useFocusEffect, useRouter } from 'expo-router';
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, useWindowDimensions, View } from 'react-native';

import { ApiError } from '../../src/api/client';
import type { KitchenBoard, KitchenToken, KitchenTokenState } from '../../src/api/kitchen';
import { useAuth } from '../../src/auth/AuthContext';
import { can } from '../../src/auth/permissions';
import { formatBusinessDay, formatDuration, formatSoldQty } from '../../src/format';
import {
  refreshKitchenCount,
  setBoardOpen,
  setCountFromBoard,
} from '../../src/kitchen/kitchenStore';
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

const s = strings.kitchen;
const REFRESH_MS = 5000;
const TICK_MS = 60000;
const HIGHLIGHT_MS = 10000;
const BAR_MS = 6000;
const COMPACT_FROM = 25;
const BOARD_MAX_WIDTH = 1600;

type Bar = { text: string; undo?: { id: number; display: string } };
type Stage = 'ontime' | 'waiting' | 'late';

function stageFor(minutes: number, amber: number, red: number): Stage {
  if (minutes >= red) return 'late';
  if (minutes >= amber) return 'waiting';
  return 'ontime';
}

const STAGE_LABEL: Record<Stage, string> = {
  ontime: s.stageOnTime,
  waiting: s.stageWaiting,
  late: s.stageLate,
};
const STAGE_COLOUR: Record<Stage, string> = {
  ontime: colours.success,
  waiting: colours.warning,
  late: colours.danger,
};

function updatedText(receivedAt: number | null, now: number): string {
  if (receivedAt === null) return s.justNow;
  const seconds = Math.max(0, Math.round((now - receivedAt) / 1000));
  if (seconds < 10) return s.justNow;
  if (seconds < 60) return s.secondsAgo(seconds);
  return s.minutesAgo(Math.round(seconds / 60));
}

export default function KitchenBoardScreen() {
  const router = useRouter();
  const { status, user, businesses, authedFetch } = useAuth();
  const business = businesses[0];
  const allowed = can(business?.permissions ?? [], 'kitchen.use');
  const { width } = useWindowDimensions();
  const visible = useAppVisible();

  const [focused, setFocused] = useState(false);
  const [board, setBoard] = useState<KitchenBoard | null>(null);
  const [receivedAt, setReceivedAt] = useState<number | null>(null);
  const [problem, setProblem] = useState<'offline' | 'off' | 'failed' | null>(null);
  const [hidden, setHidden] = useState<Set<number>>(new Set());
  const [cardErrors, setCardErrors] = useState<Record<number, string>>({});
  const [fresh, setFresh] = useState<Record<number, number>>({});
  const [bar, setBar] = useState<Bar | null>(null);
  const [now, setNow] = useState(Date.now());
  const seenIds = useRef<Set<number> | null>(null);
  const businessId = business?.id;

  useFocusEffect(
    useCallback(() => {
      setFocused(true);
      setBoardOpen(true);
      return () => {
        setFocused(false);
        setBoardOpen(false);
      };
    }, []),
  );

  const load = useCallback(async () => {
    if (!businessId) return;
    try {
      const data = await authedFetch<KitchenBoard>(
        `/businesses/${businessId}/kitchen/tokens/?status=open`,
      );
      const ids = new Set(data.tokens.map((t) => t.id));
      const known = seenIds.current;
      if (known) {
        const arrived = data.tokens.filter((t) => !known.has(t.id)).map((t) => t.id);
        if (arrived.length > 0) {
          const until = Date.now() + HIGHLIGHT_MS;
          setFresh((current) => ({
            ...current,
            ...Object.fromEntries(arrived.map((id) => [id, until])),
          }));
        }
      }
      seenIds.current = ids;
      setBoard(data);
      setReceivedAt(Date.now());
      setProblem(null);
      // A token we hid has now been dropped by the server: forget it.
      setHidden((current) => new Set([...current].filter((id) => ids.has(id))));
      setCountFromBoard(data.tokens.length);
    } catch (err) {
      if (err instanceof ApiError && err.code === 'KITCHEN_OFF') {
        setProblem('off');
        setBoard(null);
      } else if (err instanceof ApiError && err.kind === 'server' && (err.status ?? 0) < 500) {
        setProblem('failed');
      } else {
        // Offline or a server hiccup: whatever is on screen stays.
        setProblem(board ? 'offline' : 'failed');
      }
    }
  }, [authedFetch, businessId, board]);

  async function dismissCancelled(id: number) {
    const bid = businessId;
    if (!bid) return;
    // Gone at once; the next refresh confirms it.
    setBoard((current) =>
      current
        ? { ...current, notices: (current.notices ?? []).filter((n) => n.id !== id) }
        : current,
    );
    try {
      await authedFetch(`/businesses/${bid}/kitchen/notices/${id}/dismiss/`, { method: 'POST' });
    } catch {
      void load();
    }
  }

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

  // Re-render when a green highlight ends.
  useEffect(() => {
    const pending = Object.values(fresh).filter((until) => until > Date.now());
    if (pending.length === 0) return;
    const timer = setTimeout(() => setNow(Date.now()), Math.min(...pending) - Date.now() + 50);
    return () => clearTimeout(timer);
  }, [fresh]);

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
      <AppShell active="kitchen">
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

  async function done(token: KitchenToken) {
    setHidden((current) => new Set(current).add(token.id));
    setCardErrors((current) => {
      const { [token.id]: _drop, ...rest } = current;
      return rest;
    });
    try {
      const result = await authedFetch<KitchenTokenState>(
        `/businesses/${bid}/kitchen/tokens/${token.id}/close/`,
        { method: 'POST' },
      );
      if (result.already_closed) {
        setBar({
          text: result.closed_by_name ? s.alreadyDoneBy(result.closed_by_name) : s.alreadyDone,
        });
      } else {
        setBar({
          text: s.doneMessage(token.display),
          undo: { id: token.id, display: token.display },
        });
      }
      void refreshKitchenCount(bid, authedFetch);
    } catch {
      unhide(token.id);
      setCardErrors((current) => ({ ...current, [token.id]: s.closeFailed }));
    }
  }

  async function undo(id: number) {
    setBar(null);
    try {
      await authedFetch(`/businesses/${bid}/kitchen/tokens/${id}/reopen/`, { method: 'POST' });
      unhide(id);
    } catch {
      setBar({ text: s.undoFailed });
    }
    void load();
    void refreshKitchenCount(bid, authedFetch);
  }

  const isWide = width >= NAV_SIDE_BREAKPOINT;
  const tokens = (board?.tokens ?? []).filter((t) => !hidden.has(t.id));
  const earlier = (board?.earlier ?? []).filter((t) => !hidden.has(t.id));
  const compact = tokens.length >= COMPACT_FROM;
  const columns = isWide ? (compact ? 4 : 3) : 1;
  const amber = board?.amber_minutes ?? 10;
  const red = board?.red_minutes ?? 20;
  const elapsed = receivedAt === null ? 0 : (now - receivedAt) / 1000;

  return (
    <AppShell active="kitchen">
      <Screen maxWidth={BOARD_MAX_WIDTH}>
        <View style={styles.page}>
          <View style={styles.header}>
            <View style={styles.flex}>
              <Heading level={1}>{s.title}</Heading>
              {board ? (
                <Small style={styles.muted}>
                  {s.openSummary(tokens.length, updatedText(receivedAt, now))}
                </Small>
              ) : problem === null ? (
                <Small style={styles.muted}>{s.loadingBoard}</Small>
              ) : null}
            </View>
            <Pressable
              accessibilityRole="link"
              onPress={() => router.push('/kitchen/closed')}
              style={styles.linkBtn}
            >
              <Small style={styles.linkText}>{s.closedTodayLink}</Small>
            </Pressable>
          </View>

          {problem === 'offline' ? <Banner kind="warning">{s.offline}</Banner> : null}
          {problem === 'off' ? <Banner kind="error">{s.off}</Banner> : null}
          {problem === 'failed' && !board ? (
            <View style={styles.gap}>
              <Banner kind="error">{s.loadFailed}</Banner>
              <Button label={s.retry} variant="secondary" onPress={() => void load()} />
            </View>
          ) : null}

          {(board?.notices ?? []).map((notice) => (
            <View
              key={notice.id}
              style={[styles.noticeCard, isWide ? styles.noticeCardWide : null]}
              accessibilityLiveRegion="polite"
            >
              <View style={styles.noticeMain}>
                <Icon name="warning" size={22} colour={colours.danger} />
                <View style={styles.noticeTextWrap}>
                  <Body style={styles.noticeText}>{notice.text}</Body>
                  {notice.detail ? <Small style={styles.muted}>{notice.detail}</Small> : null}
                </View>
              </View>
              <View style={isWide ? styles.noticeButtonWide : null}>
                <Button
                  label={strings.openOrder.dismissNotice}
                  variant="outline"
                  onPress={() => void dismissCancelled(notice.id)}
                />
              </View>
            </View>
          ))}

          {!board && problem === null ? (
            <View style={styles.empty}>
              <ActivityIndicator color={colours.primary} />
            </View>
          ) : null}

          {board && tokens.length === 0 ? (
            <View style={styles.empty}>
              <Icon name="kitchen" size={40} colour={colours.primary} />
              <Heading level={3}>{s.emptyTitle}</Heading>
              <Small style={styles.muted}>{s.emptyBody}</Small>
            </View>
          ) : null}

          <View style={styles.grid}>
            {tokens.map((token) => {
              const minutes = Math.floor((token.age_seconds + elapsed) / 60);
              const stage = stageFor(minutes, amber, red);
              const isFresh = (fresh[token.id] ?? 0) > now;
              return (
                <View key={token.id} style={{ width: `${100 / columns}%`, padding: spacing.xs }}>
                  <TokenCard
                    token={token}
                    minutes={minutes}
                    stage={stage}
                    fresh={isFresh}
                    compact={compact}
                    error={cardErrors[token.id]}
                    onDone={() => void done(token)}
                  />
                </View>
              );
            })}
          </View>

          {earlier.length > 0 ? (
            <View style={styles.gap}>
              <Heading level={3}>{s.earlierDays}</Heading>
              <Small style={styles.muted}>{s.earlierDaysHelp}</Small>
              <View style={styles.grid}>
                {earlier.map((token) => (
                  <View key={token.id} style={{ width: `${100 / columns}%`, padding: spacing.xs }}>
                    <TokenCard
                      token={token}
                      minutes={Math.floor((token.age_seconds + elapsed) / 60)}
                      stage="late"
                      fresh={false}
                      compact={compact}
                      error={cardErrors[token.id]}
                      onDone={() => void done(token)}
                      dayLabel={
                        token.business_day ? formatBusinessDay(token.business_day) : undefined
                      }
                    />
                  </View>
                ))}
              </View>
            </View>
          ) : null}
        </View>
      </Screen>

      {bar ? (
        <View style={[styles.bar, isWide ? null : styles.barAbovePhoneNav]}>
          <Body style={styles.barText}>{bar.text}</Body>
          {bar.undo ? (
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={s.undo}
              onPress={() => void undo(bar.undo!.id)}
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

function TokenCard({
  token,
  minutes,
  stage,
  fresh,
  compact,
  error,
  onDone,
  dayLabel,
}: {
  token: KitchenToken;
  minutes: number;
  stage: Stage;
  fresh: boolean;
  compact: boolean;
  error?: string;
  onDone: () => void;
  /** Set for a token from an earlier day, so two T-003 cards can never look the same. */
  dayLabel?: string;
}) {
  const colour = STAGE_COLOUR[stage];
  return (
    <View
      style={[styles.card, compact ? styles.cardCompact : null, fresh ? styles.cardFresh : null]}
    >
      <View style={styles.cardTop}>
        <Body style={styles.tokenNumber} numberOfLines={1}>
          {token.display}
        </Body>
        <View style={[styles.timer, { borderColor: colour }]}>
          <Icon name="clock" size={16} colour={colour} />
          <Small style={[styles.timerText, { color: colour }]}>
            {formatDuration(minutes)} · {STAGE_LABEL[stage]}
          </Small>
        </View>
      </View>
      {dayLabel ? <Small style={styles.dayLabel}>{dayLabel}</Small> : null}
      <Body style={styles.label} numberOfLines={2}>
        {token.order_label}
      </Body>
      <View style={styles.chips}>
        <View style={styles.chip}>
          <Small style={styles.chipText}>{s.types[token.order_type]}</Small>
        </View>
        {token.payment === 'unpaid' ? (
          <View style={[styles.chip, styles.chipWarn]}>
            <Small style={[styles.chipText, { color: colours.warning }]}>{s.unpaid}</Small>
          </View>
        ) : null}
        {token.is_addon ? (
          <View style={[styles.chip, styles.chipAddon]}>
            <Small style={[styles.chipText, { color: colours.card }]}>{s.addon}</Small>
          </View>
        ) : null}
      </View>
      <View style={styles.items}>
        {token.items.map((item, index) => (
          <View key={`${item.name}-${index}`}>
            <Body style={styles.itemLine}>
              {formatSoldQty(item.quantity)} × {item.name}
            </Body>
            {item.note ? <Small style={styles.note}>{item.note}</Small> : null}
          </View>
        ))}
      </View>
      {error ? <Small style={styles.errorText}>{error}</Small> : null}
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={`${s.done} ${token.display}`}
        onPress={onDone}
        style={styles.doneBtn}
      >
        <Body style={styles.doneText}>{s.done}</Body>
      </Pressable>
    </View>
  );
}

const styles = StyleSheet.create({
  // A full-width card (never squeezed by its button): the text above and Dismiss full width on a
  // phone, text and Dismiss side by side on a laptop. The amber edge and warning icon mark it.
  noticeCard: {
    width: '100%',
    gap: spacing.md,
    padding: spacing.md,
    borderWidth: 2,
    borderLeftWidth: 6,
    borderColor: colours.highlight,
    borderRadius: radii.md,
    backgroundColor: colours.background,
  },
  noticeCardWide: { flexDirection: 'row', alignItems: 'center' },
  noticeMain: {
    flex: 1,
    minWidth: 0,
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: spacing.sm,
  },
  noticeTextWrap: { flex: 1, minWidth: 0, gap: 2 },
  noticeButtonWide: { width: 160 },
  noticeText: { fontFamily: fonts.bodyExtraBold },

  loading: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colours.background,
  },
  page: { gap: spacing.md },
  flex: { flex: 1, minWidth: 0 },
  gap: { gap: spacing.sm },
  header: { flexDirection: 'row', alignItems: 'flex-start', gap: spacing.md },
  muted: { color: colours.muted },
  dayLabel: { color: colours.danger, fontFamily: fonts.bodyExtraBold },
  linkBtn: { minHeight: MIN_TOUCH_TARGET, minWidth: MIN_TOUCH_TARGET, justifyContent: 'center' },
  linkText: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  empty: {
    alignItems: 'center',
    gap: spacing.sm,
    paddingVertical: spacing.xxl,
  },
  grid: { flexDirection: 'row', flexWrap: 'wrap', marginHorizontal: -spacing.xs },
  card: {
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.lg,
    padding: spacing.md,
    gap: spacing.sm,
    backgroundColor: colours.card,
  },
  cardCompact: { padding: spacing.sm, gap: spacing.xs },
  cardFresh: { borderColor: colours.success, backgroundColor: colours.mint },
  // Wraps, so in a narrow compact column the timer drops under the token number instead of squeezing it.
  cardTop: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 8,
  },
  tokenNumber: { fontFamily: fonts.headingBold, fontSize: 48, lineHeight: 54 },
  timer: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
    borderWidth: 2,
    borderRadius: radii.pill,
    paddingHorizontal: spacing.sm,
    minHeight: 32,
  },
  timerText: { fontFamily: fonts.bodyExtraBold },
  label: { fontFamily: fonts.bodyExtraBold, fontSize: type.lg },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.xs },
  chip: {
    minHeight: 28,
    justifyContent: 'center',
    paddingHorizontal: spacing.sm,
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
  },
  chipWarn: { backgroundColor: colours.card, borderWidth: 2, borderColor: colours.warning },
  chipAddon: { backgroundColor: colours.primary },
  chipText: { fontFamily: fonts.bodyExtraBold, color: colours.text },
  items: { gap: spacing.xs },
  itemLine: { fontFamily: fonts.bodyExtraBold, fontSize: 20, lineHeight: 26 },
  note: { color: colours.muted, fontSize: 16, lineHeight: 22 },
  errorText: { color: colours.danger, fontFamily: fonts.bodyExtraBold },
  doneBtn: {
    minHeight: 56,
    marginTop: spacing.sm,
    borderRadius: radii.md,
    backgroundColor: colours.primary,
    alignItems: 'center',
    justifyContent: 'center',
  },
  doneText: { color: colours.card, fontFamily: fonts.headingBold, fontSize: type.lg },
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
