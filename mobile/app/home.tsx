import { Redirect, useLocalSearchParams, useRouter } from 'expo-router';
import React, { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, useWindowDimensions, View } from 'react-native';

import type { Alert, AlertListResponse } from '../src/api/alerts';
import type { PurchaseListResponse } from '../src/api/purchases';
import type { TodayStatus } from '../src/api/counts';
import type { SaleDay } from '../src/api/sales';
import type { ReportsSummary, SalesVsCost } from '../src/api/reports';
import type { SpotCheck, SpotCheckResponse } from '../src/api/counts';
import type { BestSellers } from '../src/api/recipes';
import type { LowStockListResponse, SellItem } from '../src/api/stock';
import type { WastageListResponse } from '../src/api/wastage';
import { useAuth } from '../src/auth/AuthContext';
import { can, isLimitedRole } from '../src/auth/permissions';
import { countPhase } from '../src/countStatus';
import { useFloorState } from '../src/kitchen/floorStore';
import { formatDateTime, formatQty, formatRupees, formatTodayLong } from '../src/format';
import { greetingPeriod } from '../src/greeting';
import { TodayBlock, TodayBlockSkeleton, type BlockLine } from '../src/home/TodayBlock';
import { useKitchenOn } from '../src/invoices/useKitchenOn';
import { useRunningOrders } from '../src/orders/useRunningOrders';
import { ekAppliedCoverageStorage } from '../src/screens/ekSetupStore';
import { RecordPurchaseSheet } from '../src/screens/RecordPurchaseSheet';
import { RecordWastageSheet } from '../src/screens/RecordWastageSheet';
import { strings } from '../src/strings';
import {
  Body,
  Button,
  Card,
  Heading,
  Icon,
  type IconName,
  Muted,
  Screen,
  Small,
  SkeletonList,
  Toast,
} from '../src/ui';
import { AppShell } from '../src/ui/AppShell';
import { contentWidthFor, WORK_TWO_PANEL_MIN } from '../src/orders/orderLayout';
import { HOME_CONTENT_WIDTH, MIN_TOUCH_TARGET, WORK_MAX_WIDTH } from '../src/ui/constants';
import { colours, fonts, radii, spacing, type } from '../src/theme/tokens';

const s = strings.home;
const t = strings.today;
const th = strings.todayHome;

/** One Today-card row (opening or closing): icon/colour/label for its current state, plus a
 * "done <time> by <name>" detail line once it's done. Shared by TodayHome and OwnerHome so both
 * read Step 23b's status the same way. */
function countRowInfo(
  kind: 'opening' | 'closing',
  info: TodayStatus['opening'] | TodayStatus['closing'] | undefined,
  timezone: string,
  isFirstCount: boolean,
): { icon: IconName; colour: string; label: string; detail: string } {
  if (!info) return { icon: 'clock', colour: colours.muted, label: '', detail: '' };
  const dueIso = 'due_by' in info ? info.due_by : info.due_from;
  const phase = countPhase(info.state, dueIso, isFirstCount, Date.now());
  if (phase === 'done') {
    return {
      icon: 'success',
      colour: colours.success,
      label: kind === 'opening' ? t.openingDone : t.closingDone,
      detail:
        info.done_at && info.by ? t.doneBy(formatDateTime(info.done_at, timezone), info.by) : '',
    };
  }
  if (phase === 'skipped') {
    return { icon: 'clock', colour: colours.muted, label: t.openingSkipped, detail: '' };
  }
  if (phase === 'locked') {
    return { icon: 'clock', colour: colours.muted, label: t.closingLocked, detail: '' };
  }
  // Past its time and not counted: say it was missed (in business time), in the warning style.
  if (phase === 'missed') {
    return {
      icon: 'warning',
      colour: colours.warning,
      label: kind === 'opening' ? t.openingLate : t.closingLate,
      detail: '',
    };
  }
  if (phase === 'notDoneYet') {
    return { icon: 'clock', colour: colours.muted, label: t.openingNotDoneYet, detail: '' };
  }
  const due = dueIso;
  return {
    icon: 'clock',
    colour: colours.muted,
    label:
      kind === 'opening'
        ? t.openingDue(formatDateTime(due, timezone))
        : t.closingDue(formatDateTime(due, timezone)),
    detail: '',
  };
}

function nextActionLabel(nextAction: TodayStatus['next_action'] | undefined): string | null {
  if (nextAction === 'opening') return t.startOpening;
  if (nextAction === 'closing') return t.startClosing;
  return null;
}

export default function Home() {
  const { status, user, businesses } = useAuth();
  const business = businesses[0];
  const permissions = business?.permissions ?? [];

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

  // Service staff only ever need the Floor: a Today or Home link goes straight there.
  if (business?.role === 'service') {
    return <Redirect href="/floor" />;
  }
  if (isLimitedRole(permissions)) {
    return <TodayHome />;
  }
  return <OwnerHome />;
}

/** Head chef / Helper: a greeting, two big buttons, the deadline, and today's entries — their own
 * for a Helper, the team's for a Head chef (who also gets a team-progress line). */
function TodayHome() {
  const router = useRouter();
  const { user, businesses, authedFetch } = useAuth();
  const business = businesses[0];
  const permissions = business?.permissions ?? [];
  const canRecordWastage = can(permissions, 'wastage.create');
  const canSeeLowStock = can(permissions, 'stock.low_stock_view');
  // The count card and the entries list belong to people who can count / see wastage entries; a
  // role without them used to get an empty card built from a refused request.
  const canCount = can(permissions, 'counts.create') || can(permissions, 'counts.status');
  const canSeeEntries =
    can(permissions, 'wastage.view_own') || can(permissions, 'wastage.view_all');
  const timezone = business?.timezone ?? 'Asia/Kolkata';

  const [today, setToday] = useState<TodayStatus | null>(null);
  const [wastage, setWastage] = useState<WastageListResponse | null>(null);
  const [lowStockCount, setLowStockCount] = useState(0);
  const [loading, setLoading] = useState(true);
  const [wasteSheetVisible, setWasteSheetVisible] = useState(false);
  const [toast, setToast] = useState<string | null>(null);

  const load = useCallback(() => {
    if (!business) return;
    setLoading(true);
    const jobs: Promise<unknown>[] = [];
    if (canCount) {
      jobs.push(authedFetch<TodayStatus>(`/businesses/${business.id}/today/`).then(setToday));
    }
    if (canSeeEntries) {
      jobs.push(
        authedFetch<WastageListResponse>(`/businesses/${business.id}/wastage/`).then(setWastage),
      );
    }
    Promise.all(jobs.map((job) => job.catch(() => undefined))).finally(() => setLoading(false));
    if (canSeeLowStock) {
      authedFetch<LowStockListResponse>(`/businesses/${business.id}/stock/low-stock/`)
        .then((response) => setLowStockCount(response.results.length))
        .catch(() => {});
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [business, authedFetch, canSeeLowStock, canCount, canSeeEntries]);

  useEffect(() => {
    load();
  }, [load]);

  if (!user || !business) {
    return (
      <AppShell active="home">
        <Screen maxWidth={HOME_CONTENT_WIDTH}>
          <SkeletonList count={3} height={100} />
        </Screen>
      </AppShell>
    );
  }

  const isHeadChef = can(permissions, 'counts.status');
  const startLabel = nextActionLabel(today?.next_action);

  return (
    <AppShell active="home">
      <Screen maxWidth={HOME_CONTENT_WIDTH}>
        <View style={styles.todayHero}>
          <Heading level={1} style={styles.todayHeroTitle}>
            {t.greeting(user.name, greetingPeriod(timezone))}
          </Heading>
          <Body style={styles.todayHeroSubtitle}>{t.subtitle}</Body>
        </View>

        {canCount ? (
          <Card style={styles.todayCountCard}>
            {(['opening', 'closing'] as const).map((kind) => {
              const row = countRowInfo(
                kind,
                today?.[kind],
                timezone,
                today?.is_first_count ?? false,
              );
              return (
                <View key={kind} style={styles.countStateRow}>
                  <Icon name={row.icon} size={18} colour={row.colour} />
                  <View style={styles.countStateTextWrap}>
                    <Body style={[styles.deadlineTitle, { color: row.colour }]}>{row.label}</Body>
                    {row.detail ? <Small style={styles.deadlineSub}>{row.detail}</Small> : null}
                  </View>
                </View>
              );
            })}
            {isHeadChef && today?.team_progress ? (
              <Small style={styles.deadlineSub}>
                {t.teamProgress(today.team_progress.counted, today.team_progress.total)}
              </Small>
            ) : null}
            {startLabel ? (
              <Button label={startLabel} variant="primary" onPress={() => router.push('/count')} />
            ) : (
              <Small style={styles.deadlineSub}>{t.bothDoneTitle}</Small>
            )}
          </Card>
        ) : null}

        {canSeeLowStock && lowStockCount > 0 ? (
          <Pressable
            accessibilityRole="button"
            style={styles.setupCard}
            onPress={() => router.push('/stock/low-stock')}
          >
            <View style={styles.setupIcon}>
              <Icon name="alert" size={20} colour={colours.card} />
            </View>
            <View style={styles.entryMain}>
              <Body style={styles.attentionTitle}>{s.lowStockTitle(lowStockCount)}</Body>
              <Small style={styles.entryMeta}>{s.lowStockBody}</Small>
            </View>
            <Icon name="chevronRight" size={20} colour={colours.muted} />
          </Pressable>
        ) : null}

        {canRecordWastage ? (
          <View style={styles.bigActionsGrid}>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={t.recordWastage}
              style={styles.bigAction}
              onPress={() => setWasteSheetVisible(true)}
            >
              <View style={styles.bigActionIcon}>
                <Icon name="wastage" size={22} colour={colours.primary} />
              </View>
              <Heading level={3}>{t.recordWastage}</Heading>
              <Small style={styles.bigActionHint}>{t.recordWastageHint}</Small>
            </Pressable>
          </View>
        ) : null}

        {canSeeEntries ? (
          <View>
            <Small style={styles.sectionLabel}>
              {isHeadChef ? t.entriesHeading : t.entriesHeadingMine}
            </Small>
            <Small style={styles.sectionSub}>{isHeadChef ? t.entriesSub : t.entriesSubMine}</Small>
            {loading ? (
              <SkeletonList count={2} height={60} />
            ) : wastage && wastage.results.length > 0 ? (
              <View style={styles.entryList}>
                {wastage.results.map((entry) => (
                  <View key={entry.id} style={styles.entryRow}>
                    <View style={styles.entryIcon}>
                      <Icon name="wastage" size={20} colour={colours.primary} />
                    </View>
                    <View style={styles.entryMain}>
                      <Body style={styles.entryTitle}>
                        {entry.stock_item_name} ·{' '}
                        {formatQty(entry.quantity, entry.unit, {
                          quantity: entry.display_quantity,
                          unit: entry.display_unit,
                        })}
                      </Body>
                      <Small style={styles.entryMeta}>
                        {strings.wastageForm.reasons[entry.reason] ?? entry.reason} ·{' '}
                        {formatDateTime(entry.recorded_at, timezone)}
                      </Small>
                    </View>
                  </View>
                ))}
              </View>
            ) : (
              <Body style={styles.emptyText}>{t.entriesEmpty}</Body>
            )}
          </View>
        ) : null}
      </Screen>

      <RecordWastageSheet
        visible={wasteSheetVisible}
        onClose={() => setWasteSheetVisible(false)}
        onSaved={() => {
          setWasteSheetVisible(false);
          setToast(strings.wastageForm.savedToast);
          load();
        }}
      />
      <Toast message={toast} onHide={() => setToast(null)} />
    </AppShell>
  );
}

/** Owner / Manager "Today": the owner's day in order — Sales, Stock, Wastage, Reports — each block
 * with today's number and one main button, then the alerts strip. Setup cards stay on top until the
 * setup is done; after that one small "Finish setup" card sits at the bottom. */
function OwnerHome() {
  const { width: windowWidth } = useWindowDimensions();
  // Desktop (docs/design/LAYOUT.md): the four blocks sit in a 2x2 grid once the content, beside the
  // side menu, is wide enough; a phone keeps the one column.
  const homeWide = contentWidthFor(windowWidth) >= WORK_TWO_PANEL_MIN;
  const router = useRouter();
  const params = useLocalSearchParams<{ saved?: string }>();
  const { user, businesses, authedFetch, refreshMe } = useAuth();
  const business = businesses[0]!;
  const [dismissing, setDismissing] = useState(false);
  const [purchaseSummary, setPurchaseSummary] = useState<PurchaseListResponse['summary'] | null>(
    null,
  );
  const [salesDay, setSalesDay] = useState<SaleDay | null>(null);
  const [needsIngredientsCount, setNeedsIngredientsCount] = useState(0);
  const [bestSellers, setBestSellers] = useState<BestSellers | null>(null);
  // C4: a spot check that is due now (staff who can count).
  const [spot, setSpot] = useState<SpotCheck | null>(null);
  const [checkRecipesCount, setCheckRecipesCount] = useState(0);
  // The Today status could not be loaded: the Stock card still shows, with a way in and a retry.
  const [todayFailed, setTodayFailed] = useState(false);
  const [lowStockCount, setLowStockCount] = useState<number | null>(null);
  const [weekCost, setWeekCost] = useState<SalesVsCost | null>(null);
  const [recipeCoveragePct, setRecipeCoveragePct] = useState<string | null>(null);
  const [today, setToday] = useState<TodayStatus | null>(null);
  const [alerts, setAlerts] = useState<Alert[] | null>(null);
  const [purchaseSheetVisible, setPurchaseSheetVisible] = useState(false);
  const [wasteSheetVisible, setWasteSheetVisible] = useState(false);
  const [toast, setToast] = useState<string | null>(null);

  const permissions = business.permissions;
  const canSeePurchases = can(permissions, 'purchases.view');
  const canRecordPurchase = can(permissions, 'purchases.create');
  const canRecordWastage = can(permissions, 'wastage.create');
  const canStartCount = can(permissions, 'counts.create');
  // Floor is on (open orders or kitchen tokens) and this person may see it: a way in from Home.
  const floorState = useFloorState();
  const canSeeFloor = can(permissions, 'floor.view') && floorState.enabled === true;
  const canSeeSales = can(permissions, 'sales.view');
  const canRecordSales = can(permissions, 'sales.create');
  const orderOn = useKitchenOn(canRecordSales);
  const running = useRunningOrders(orderOn);
  const canSeeAlerts = can(permissions, 'alerts.view');
  const alertsOnPlan = business.plan?.limits.alerts !== false;
  const canSeeLowStock = can(permissions, 'stock.low_stock_view');
  const canSeeReports = can(permissions, 'reports.view');
  const timezone = business.timezone;
  const isOwner = business.role === 'owner';

  const loadToday = useCallback(() => {
    if (canSeePurchases) {
      authedFetch<PurchaseListResponse>(`/businesses/${business.id}/purchases/`)
        .then((response) => setPurchaseSummary(response.summary))
        .catch(() => {});
    }
    if (canSeeSales) {
      const today_ = new Intl.DateTimeFormat('en-CA', { timeZone: timezone }).format(new Date());
      // The same call as the Sales screen's Daily summary, so the two always show the same total.
      authedFetch<SaleDay>(`/businesses/${business.id}/sales/day/?date=${today_}`)
        .then(setSalesDay)
        .catch(() => {});
    }
    if (can(permissions, 'counts.create')) {
      authedFetch<SpotCheckResponse>(`/businesses/${business.id}/counts/spot/`)
        .then((response) => setSpot(response.check))
        .catch(() => {});
    }
    if (isOwner) {
      authedFetch<SellItem[]>(`/businesses/${business.id}/sell-items/`)
        .then((items) => {
          // Only dishes on sale: no ingredients yet vs an EK estimate waiting to be checked.
          const live = items.filter((item) => item.active);
          setNeedsIngredientsCount(live.filter((item) => item.recipe_status === 'none').length);
          setCheckRecipesCount(live.filter((item) => item.recipe_status === 'unconfirmed').length);
        })
        .catch(() => {});
      // Until the top ten dishes have recipes, the nudge points only at those ten.
      authedFetch<BestSellers>(`/businesses/${business.id}/recipes/best-sellers/`)
        .then(setBestSellers)
        .catch(() => {});
    }
    if (canSeeAlerts && alertsOnPlan) {
      authedFetch<AlertListResponse>(`/businesses/${business.id}/alerts/`)
        .then((response) => setAlerts(response.results))
        .catch(() => {});
    }
    if (canSeeLowStock) {
      authedFetch<LowStockListResponse>(`/businesses/${business.id}/stock/low-stock/`)
        .then((response) => setLowStockCount(response.results.length))
        .catch(() => {});
    }
    if (canSeeReports) {
      // Step EK-4c-2: a just-applied EK setup's own coverage number (its recipes are UNCONFIRMED, so
      // the live report, which only trusts CONFIRMED, wouldn't show it yet) wins once, then clears.
      ekAppliedCoverageStorage.takeAndClear(business.id).then((applied) => {
        if (applied != null) setRecipeCoveragePct(applied);
        authedFetch<ReportsSummary>(`/businesses/${business.id}/reports/summary/?period=7d`)
          .then((response) => {
            setWeekCost(response.sales_vs_cost);
            if (applied == null) setRecipeCoveragePct(response.recipe_coverage_pct);
          })
          .catch(() => {});
      });
    }
    setTodayFailed(false);
    authedFetch<TodayStatus>(`/businesses/${business.id}/today/`)
      .then(setToday)
      .catch(() => setTodayFailed(true));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [
    business.id,
    canSeePurchases,
    canSeeSales,
    canSeeAlerts,
    alertsOnPlan,
    canSeeLowStock,
    canSeeReports,
    isOwner,
    timezone,
  ]);

  useEffect(() => {
    loadToday();
  }, [loadToday]);

  // Doesn't strip the `saved` query param immediately — replacing the URL right away can remount
  // this screen before the toast state it just set has painted, losing it. The Toast's own onHide
  // cleans it up instead, once it's actually been shown.
  useEffect(() => {
    if (params.saved !== 'sales') return;
    setToast(strings.salesForm.savedToast);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params.saved]);

  const skippedSteps = business.skipped_steps;
  const checklistDismissed = Boolean(business.checklist_dismissed_at);
  const setupOpen = isOwner && skippedSteps.length > 0 && !checklistDismissed;
  const firstCountLeft = isOwner && today?.is_first_count === true;
  const topPending = bestSellers !== null && bestSellers.total > 0 && !bestSellers.all_top_done;
  const needsCount = topPending
    ? bestSellers.total - bestSellers.done
    : bestSellers
      ? bestSellers.needs_recipe_total
      : needsIngredientsCount;
  const recipesLeft = isOwner && needsCount + checkRecipesCount > 0;
  const recipesFilter = needsCount > 0 ? 'needs_ingredients' : 'check_recipes';
  const recipesRoute = topPending
    ? '/recipes/best-sellers?returnTo=settings'
    : `/settings/sell?filter=${recipesFilter}`;
  const setupLeft = (firstCountLeft ? 1 : 0) + (recipesLeft ? 1 : 0);

  async function handleDismissChecklist() {
    setDismissing(true);
    try {
      await authedFetch(`/businesses/${business.id}/`, {
        method: 'PATCH',
        body: { dismiss_checklist: true },
      });
      await refreshMe();
    } finally {
      setDismissing(false);
    }
  }

  function openSetupLeft() {
    router.push(firstCountLeft ? '/count' : `/settings/sell?filter=${recipesFilter}`);
  }

  // --- Sales ---
  const summary = salesDay?.summary ?? null;
  const billCount = summary ? summary.invoices + summary.manual_entries : 0;
  const paidBy = summary?.payments_by_mode ?? {};
  const cashIn = Number(paidBy.cash ?? 0);
  const digitalIn = Object.entries(paidBy)
    .filter(([mode]) => mode !== 'cash')
    .reduce((sum, [, amount]) => sum + Number(amount), 0);
  const unpaidBills = (salesDay?.orders ?? []).filter(
    (order) => order.payment_status === 'unpaid' || order.payment_status === 'part_paid',
  ).length;
  const salesLines: BlockLine[] = [];
  if (summary) {
    salesLines.push({ text: billCount === 0 ? th.noBills : th.bills(billCount) });
    if (cashIn > 0 || digitalIn > 0) {
      salesLines.push({
        text: [th.cash(formatRupees(cashIn)), th.digital(formatRupees(digitalIn))].join(' · '),
      });
    }
    if (unpaidBills > 0) {
      salesLines.push({ text: th.unpaidBills(unpaidBills), colour: colours.warning });
    }
    if (running && running.orders.length > 0) {
      salesLines.push({
        text: strings.openOrder.runningHome(running.orders.length, formatRupees(running.total)),
        onPress: () => router.push('/floor'),
      });
    }
  }

  // --- Stock ---
  // The headline is the count status: the opening count until it is done, then the closing count.
  // "Bought today" and the low items are smaller lines under it.
  const stockLines: BlockLine[] = [];
  let stockHeadline = '';
  let stockHeadlineColour: string | undefined;
  if (today) {
    const opening = countRowInfo('opening', today.opening, timezone, today.is_first_count);
    const closing = countRowInfo('closing', today.closing, timezone, today.is_first_count);
    // The opening count leads until it is done (or skipped for today); then the closing count.
    const openingSettled = today.opening.state === 'done' || today.opening.state === 'skipped';
    const lead = openingSettled && closing.label ? closing : opening;
    stockHeadline = lead.label;
    stockHeadlineColour = lead.colour;
    const other = lead === opening ? closing : opening;
    if (other.label) stockLines.push({ text: other.label, colour: other.colour });
  }
  if (canSeePurchases && purchaseSummary) {
    stockLines.push({ text: th.boughtToday(formatRupees(purchaseSummary.bought_today)) });
  }
  if (canSeeLowStock && lowStockCount !== null) {
    stockLines.push(
      lowStockCount > 0
        ? { text: th.lowItems(lowStockCount), colour: colours.warning }
        : { text: th.nothingLow },
    );
  }
  const startLabel = nextActionLabel(today?.next_action);

  // --- Wastage ---
  const wastageEntries = today?.wastage_entries_today ?? 0;
  const wastageValue = today?.wastage_value_today;
  const wastageHeadline =
    wastageValue !== undefined
      ? formatRupees(wastageValue)
      : wastageEntries === 0
        ? th.noWastage
        : th.wastageEntries(wastageEntries);

  // --- Reports ---
  const rawCost = weekCost?.cost_pct ?? null;
  // No sales, or no known cost, comes back as nothing or 0: that is "not enough data", not 0%.
  const costPct = rawCost !== null && Number(rawCost) > 0 ? rawCost : null;
  const targetPct = weekCost ? Math.round(Number(weekCost.target_cost_pct)) : null;
  const reportsHeadline =
    costPct !== null ? th.foodCostHeadline(String(Math.round(Number(costPct)))) : th.notEnoughData;
  const reportsLines: BlockLine[] = [];
  if (costPct !== null && targetPct !== null) {
    reportsLines.push({
      text: th.foodCostLine(String(targetPct)),
      colour: Number(costPct) > targetPct ? colours.warning : undefined,
    });
  }
  if (recipeCoveragePct !== null) {
    reportsLines.push({ text: s.recipeCoverageTitle(recipeCoveragePct) });
  }

  const newBillRoute = orderOn ? '/orders/new?returnTo=home' : '/invoices/new?returnTo=home';

  const setupCards = (
    <>
      {setupOpen ? (
        <Card>
          <View style={styles.checklistHeader}>
            <Body style={styles.checklistTitle}>{s.checklistTitle}</Body>
            <Pressable
              accessibilityRole="button"
              onPress={handleDismissChecklist}
              disabled={dismissing}
            >
              <Small style={styles.dismissLink}>{s.dismissChecklist}</Small>
            </Pressable>
          </View>
          {skippedSteps.map((step) => (
            <View key={step} style={styles.checklistRow}>
              <Body style={styles.checklistStepTitle}>{s.stepTitles[step] ?? `Step ${step}`}</Body>
              <Pressable accessibilityRole="button" onPress={() => router.push(`/setup/${step}`)}>
                <Small style={styles.continueLink}>{s.continueStep}</Small>
              </Pressable>
            </View>
          ))}
        </Card>
      ) : null}
      {setupOpen && firstCountLeft ? (
        <Pressable
          accessibilityRole="button"
          style={styles.setupCard}
          onPress={() => router.push('/count')}
        >
          <View style={styles.setupIcon}>
            <Icon name="info" size={20} colour={colours.card} />
          </View>
          <View style={styles.entryMain}>
            <Body style={styles.attentionTitle}>{s.firstCountTitle}</Body>
            <Small style={styles.entryMeta}>{s.firstCountBody}</Small>
          </View>
          <Icon name="chevronRight" size={20} colour={colours.muted} />
        </Pressable>
      ) : null}
      {setupOpen && recipesLeft ? (
        <Pressable
          accessibilityRole="button"
          style={styles.setupCard}
          onPress={() => router.push(recipesRoute)}
        >
          <View style={styles.setupIcon}>
            <Icon name="info" size={20} colour={colours.card} />
          </View>
          <View style={styles.entryMain}>
            <Body style={styles.attentionTitle}>
              {needsCount > 0
                ? s.needsIngredientsTitle(needsCount)
                : s.checkRecipesTitle(checkRecipesCount)}
            </Body>
            <Small style={styles.entryMeta}>
              {needsCount > 0 ? s.needsIngredientsBody : s.checkRecipesBody}
            </Small>
          </View>
          <Icon name="chevronRight" size={20} colour={colours.muted} />
        </Pressable>
      ) : null}
    </>
  );

  const salesBlock = !canSeeSales ? null : !summary ? (
    <TodayBlockSkeleton />
  ) : (
    <TodayBlock
      title={th.sales}
      icon="sales"
      headline={formatRupees(summary.sales_total)}
      lines={salesLines}
    >
      {canRecordSales ? (
        <Button label={th.newBill} variant="primary" onPress={() => router.push(newBillRoute)} />
      ) : null}
      <View style={styles.blockLinks}>
        <Pressable accessibilityRole="link" onPress={() => router.push('/sales')}>
          <Small style={styles.continueLink}>{th.todaysBills}</Small>
        </Pressable>
        {canRecordSales ? (
          <Pressable
            accessibilityRole="link"
            onPress={() => router.push('/record-sale?returnTo=home')}
          >
            <Small style={styles.continueLink}>{th.recordManually}</Small>
          </Pressable>
        ) : null}
        {canSeeFloor ? (
          <Pressable accessibilityRole="link" onPress={() => router.push('/floor')}>
            <Small style={styles.continueLink}>
              {th.floorLink(floorState.running, floorState.ready)}
            </Small>
          </Pressable>
        ) : null}
      </View>
    </TodayBlock>
  );

  const stockBlock = today ? (
    <TodayBlock
      title={th.stock}
      icon="stock"
      headline={stockHeadline}
      headlineColour={stockHeadlineColour}
      headlineSmall
      lines={stockLines}
      row={homeWide}
    >
      {canStartCount ? (
        <Button
          label={startLabel ?? th.countStock}
          variant="outline"
          onPress={() => router.push('/count')}
        />
      ) : null}
      {canRecordPurchase ? (
        <Button
          label={th.recordPurchase}
          variant="outline"
          onPress={() => setPurchaseSheetVisible(true)}
        />
      ) : null}
    </TodayBlock>
  ) : todayFailed ? (
    <TodayBlock
      title={th.stock}
      icon="stock"
      headline={th.stockUnavailable}
      headlineSmall
      lines={[]}
    >
      {canStartCount ? (
        <Button label={th.countStock} variant="outline" onPress={() => router.push('/count')} />
      ) : null}
      <Button label={th.retry} variant="outline" onPress={loadToday} />
    </TodayBlock>
  ) : (
    <TodayBlockSkeleton />
  );

  const wastageBlock = today ? (
    <TodayBlock
      title={th.wastage}
      icon="wastage"
      headline={wastageHeadline}
      lines={
        wastageValue !== undefined && wastageEntries > 0
          ? [{ text: th.wastageEntries(wastageEntries) }]
          : []
      }
    >
      {canRecordWastage ? (
        <Button
          label={th.recordWastage}
          variant="outline"
          onPress={() => setWasteSheetVisible(true)}
        />
      ) : null}
    </TodayBlock>
  ) : (
    <TodayBlockSkeleton />
  );

  const reportsBlock = !canSeeReports ? null : !weekCost ? (
    <TodayBlockSkeleton />
  ) : (
    <TodayBlock title={th.reports} icon="reports" headline={reportsHeadline} lines={reportsLines}>
      <Button
        label={th.seeReports}
        variant="outline"
        onPress={() => router.push('/reports?period=7d' as Parameters<typeof router.push>[0])}
      />
    </TodayBlock>
  );

  const alertsStrip = canSeeAlerts ? (
    alertsOnPlan ? (
      alerts && alerts.length > 0 ? (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={th.alerts(alerts.length)}
          style={styles.alertsStrip}
          onPress={() => router.push('/alerts')}
        >
          <View style={[styles.attentionIcon, { backgroundColor: colours.warning }]}>
            <Icon name="alert" size={20} colour={colours.card} />
          </View>
          <View style={styles.entryMain}>
            <Body style={styles.attentionTitle}>{th.alerts(alerts.length)}</Body>
            {alerts.slice(0, 2).map((alert) => (
              <Small key={alert.key} style={styles.entryMeta} numberOfLines={1}>
                {alert.title}
              </Small>
            ))}
          </View>
          <Small style={styles.continueLink}>{th.viewAlerts}</Small>
        </Pressable>
      ) : null
    ) : (
      <Small style={styles.entryMeta}>{th.alertsLocked}</Small>
    )
  ) : null;

  const blocks = [salesBlock, stockBlock, wastageBlock, reportsBlock].filter(Boolean);

  return (
    <AppShell active="home">
      <Screen maxWidth={homeWide ? WORK_MAX_WIDTH : HOME_CONTENT_WIDTH}>
        <View>
          <Heading level={1} style={homeWide ? undefined : styles.greetingPhone}>
            {s.greeting(user!.name, greetingPeriod(timezone))}
          </Heading>
          <Muted>{`${business.name} · ${formatTodayLong(timezone)}`}</Muted>
        </View>

        {spot ? (
          <Pressable
            accessibilityRole="button"
            style={styles.setupCard}
            onPress={() => router.push('/spot-check')}
          >
            <View style={styles.setupIcon}>
              <Icon name="info" size={20} colour={colours.card} />
            </View>
            <View style={styles.entryMain}>
              <Body style={styles.attentionTitle}>{strings.spot.cardTitle(spot.items.length)}</Body>
              <Small style={styles.entryMeta}>{strings.spot.cardBody}</Small>
            </View>
            <Icon name="chevronRight" size={20} colour={colours.muted} />
          </Pressable>
        ) : null}

        {setupOpen ? setupCards : null}

        {homeWide ? (
          <View style={styles.blockGrid}>
            {blocks.map((block, index) => (
              <View key={index} style={styles.blockCell}>
                {block}
              </View>
            ))}
          </View>
        ) : (
          blocks.map((block, index) => <View key={index}>{block}</View>)
        )}

        {alertsStrip}

        {!setupOpen && setupLeft > 0 ? (
          <Pressable accessibilityRole="button" style={styles.finishSetup} onPress={openSetupLeft}>
            <Small style={styles.continueLink}>{th.finishSetup(setupLeft)}</Small>
            <Icon name="chevronRight" size={16} colour={colours.muted} />
          </Pressable>
        ) : null}
      </Screen>

      <RecordPurchaseSheet
        visible={purchaseSheetVisible}
        onClose={() => setPurchaseSheetVisible(false)}
        onSaved={() => {
          setPurchaseSheetVisible(false);
          setToast(strings.purchase.savedToast);
          loadToday();
        }}
      />
      <RecordWastageSheet
        visible={wasteSheetVisible}
        onClose={() => setWasteSheetVisible(false)}
        onSaved={() => {
          setWasteSheetVisible(false);
          setToast(strings.wastageForm.savedToast);
          loadToday();
        }}
      />
      <Toast
        message={toast}
        onHide={() => {
          setToast(null);
          if (params.saved) router.replace('/home');
        }}
      />
    </AppShell>
  );
}

const styles = StyleSheet.create({
  // One line, about 22px, on a phone.
  greetingPhone: { fontSize: 20, lineHeight: 26 },
  loading: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colours.background,
  },
  // The prototype's bug: a decorative circle sat behind the subtitle with white text on orange,
  // unreadable. Fixed by shrinking the circle into a corner behind nothing but padding — no text
  // is ever layered on top of it.
  checklistHeader: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    marginBottom: spacing.sm,
  },
  checklistTitle: {
    fontFamily: fonts.bodyExtraBold,
    fontSize: type.md,
  },
  dismissLink: {
    color: colours.muted,
    fontFamily: fonts.bodyExtraBold,
    textDecorationLine: 'underline',
  },
  checklistRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingVertical: spacing.sm,
  },
  checklistStepTitle: {
    flex: 1,
  },
  continueLink: {
    color: colours.primary,
    fontFamily: fonts.bodyExtraBold,
    textDecorationLine: 'underline',
  },
  countStateRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  todayCountCard: {
    gap: spacing.sm,
  },
  countStateTextWrap: {
    flex: 1,
    minWidth: 0,
    gap: 2,
  },
  sectionLabel: {
    color: colours.muted,
    marginBottom: spacing.xs,
    fontFamily: fonts.bodyExtraBold,
  },
  sectionSub: {
    color: colours.muted,
    marginBottom: spacing.sm,
  },
  attentionIcon: {
    width: 36,
    height: 36,
    borderRadius: radii.md,
    backgroundColor: colours.warning,
    alignItems: 'center',
    justifyContent: 'center',
  },
  attentionTitle: {
    fontFamily: fonts.bodyExtraBold,
  },
  setupCard: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    borderWidth: 2,
    borderColor: colours.primary,
    borderRadius: radii.lg,
    padding: spacing.md,
  },
  setupIcon: {
    width: 36,
    height: 36,
    borderRadius: radii.md,
    backgroundColor: colours.primary,
    alignItems: 'center',
    justifyContent: 'center',
  },
  blockGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.md },
  blockCell: { flexBasis: '48%', flexGrow: 1, minWidth: 0 },
  blockLinks: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.md, minHeight: 32 },
  alertsStrip: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    minHeight: MIN_TOUCH_TARGET,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
  },
  finishSetup: {
    flexDirection: 'row',
    alignItems: 'center',
    alignSelf: 'flex-start',
    gap: spacing.xs,
    minHeight: 32,
  },
  actionLabelDisabled: {
    fontFamily: fonts.bodyExtraBold,
    color: colours.muted,
  },
  comingSoonBadge: {
    color: colours.muted,
  },
  todayHero: {
    backgroundColor: colours.primary,
    borderRadius: radii.lg,
    padding: spacing.lg,
    gap: spacing.xs,
  },
  todayHeroTitle: {
    color: colours.card,
  },
  todayHeroSubtitle: {
    color: colours.card,
    opacity: 0.92,
  },
  bigActionsGrid: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.md,
  },
  bigAction: {
    flex: 1,
    minWidth: 150,
    minHeight: 120,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.lg,
    padding: spacing.lg,
    justifyContent: 'space-between',
    gap: spacing.xs,
  },
  bigActionIcon: {
    width: 44,
    height: 44,
    borderRadius: radii.md,
    backgroundColor: colours.mint,
    alignItems: 'center',
    justifyContent: 'center',
  },
  bigActionHint: {
    color: colours.muted,
  },
  deadlineTitle: {
    fontFamily: fonts.bodyExtraBold,
  },
  deadlineSub: {
    color: colours.text,
  },
  entryList: {
    gap: spacing.sm,
  },
  entryRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    padding: spacing.md,
  },
  entryIcon: {
    width: 40,
    height: 40,
    borderRadius: radii.md,
    backgroundColor: colours.mint,
    alignItems: 'center',
    justifyContent: 'center',
  },
  entryMain: {
    flex: 1,
    gap: 2,
  },
  entryTitle: {
    fontFamily: fonts.bodyExtraBold,
  },
  entryMeta: {
    color: colours.muted,
  },
  emptyText: {
    color: colours.muted,
  },
});
