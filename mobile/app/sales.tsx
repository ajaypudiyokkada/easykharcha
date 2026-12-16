import { Redirect, useLocalSearchParams, useRouter } from 'expo-router';
import React, { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, useWindowDimensions, View } from 'react-native';

import type { SaleDay, SaleDayItem, SaleOrder } from '../src/api/sales';
import { useKitchenOn } from '../src/invoices/useKitchenOn';
import { useAuth } from '../src/auth/AuthContext';
import { can } from '../src/auth/permissions';
import {
  formatDate,
  formatDateTime,
  formatRupees,
  formatShortDateTime,
  formatSoldQty,
} from '../src/format';
import { contentWidthFor } from '../src/orders/orderLayout';
import { RunningOrdersList } from '../src/orders/RunningOrdersList';
import { useRunningOrders } from '../src/orders/useRunningOrders';
import { OrderCard } from '../src/sales/OrderCard';
import { SalesTop } from '../src/tabs/SalesTop';
import { strings } from '../src/strings';
import { colours, fonts, radii, spacing, type } from '../src/theme/tokens';
import {
  AppShell,
  Body,
  Button,
  Card,
  ConfirmDialog,
  EmptyState,
  Heading,
  Icon,
  NoAccess,
  ReadError,
  Screen,
  SkeletonList,
  Small,
  Toast,
} from '../src/ui';
import { HOME_CONTENT_WIDTH, WORK_MAX_WIDTH } from '../src/ui/constants';

const s = strings.sales;

// Step 93: a centred column on a tablet.
const SALES_CONTENT_WIDTH = HOME_CONTENT_WIDTH;
const WIDE_PAGE_MIN = 1000;

function businessToday(timeZone: string): string {
  return new Intl.DateTimeFormat('en-CA', { timeZone }).format(new Date());
}

function addDays(dateStr: string, delta: number): string {
  const [y, m, d] = dateStr.split('-').map(Number);
  const dt = new Date(Date.UTC(y, m - 1, d));
  dt.setUTCDate(dt.getUTCDate() + delta);
  return dt.toISOString().slice(0, 10);
}

export default function Sales() {
  const router = useRouter();
  const params = useLocalSearchParams<{ saved?: string; date?: string }>();
  const { status, user, businesses, authedFetch } = useAuth();
  const kitchenOn = useKitchenOn();
  const running = useRunningOrders(kitchenOn);
  const business = businesses[0];
  const permissions = business?.permissions ?? [];
  const timezone = business?.timezone ?? 'Asia/Kolkata';
  const { width: windowWidth } = useWindowDimensions();
  // A laptop (content from 1000px): the list on the left, Running orders always on the right.
  const wide = contentWidthFor(windowWidth) >= WIDE_PAGE_MIN;
  const today = businessToday(timezone);

  const [date, setDate] = useState(today);
  const [view, setView] = useState<'summary' | 'invoice'>('summary');
  const [duesOnly, setDuesOnly] = useState(false);
  const [data, setData] = useState<SaleDay | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [orderDelete, setOrderDelete] = useState<SaleOrder | null>(null);
  const [deleting, setDeleting] = useState(false);
  const [toast, setToast] = useState<string | null>(null);

  const load = useCallback(() => {
    if (!business) return;
    setLoading(true);
    setFailed(false);
    authedFetch<SaleDay>(`/businesses/${business.id}/sales/day/?date=${date}`)
      .then(setData)
      .catch(() => setFailed(true))
      .finally(() => setLoading(false));
  }, [business, date, authedFetch]);

  useEffect(() => {
    load();
  }, [load]);

  // Returning here from the Record a sale hub after a save — restore the date being viewed when
  // the hub was opened and show the same toast the inline sheet used to show. Doesn't strip the
  // query params immediately — replacing the URL right away can remount this screen before the
  // toast state it just set has painted, losing it.
  useEffect(() => {
    if (!params.saved && !params.date) return;
    if (params.date) setDate(params.date);
    if (params.saved === 'sales') setToast(strings.salesForm.savedToast);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [params.saved, params.date]);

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
  if (!can(permissions, 'sales.view')) {
    return (
      <AppShell active="sales">
        <Screen maxWidth={SALES_CONTENT_WIDTH}>
          <NoAccess />
        </Screen>
      </AppShell>
    );
  }

  const canRecord = can(permissions, 'sales.create');
  const canDelete = can(permissions, 'sales.delete');
  const isToday = date === today;

  async function handleOrderDelete() {
    if (!business || !orderDelete) return;
    setDeleting(true);
    try {
      await authedFetch(`/businesses/${business.id}/sales/orders/delete/`, {
        method: 'POST',
        body: { sale_ids: orderDelete.sale_ids },
      });
      setOrderDelete(null);
      setToast(s.deletedToast);
      load();
    } catch {
      setOrderDelete(null);
      setFailed(true);
    } finally {
      setDeleting(false);
    }
  }

  const openInvoice = (id: number | string) => router.push(`/invoices/${id}`);

  const lastUpdateCard = data?.summary ? (
    <Card style={styles.statCard}>
      <Small style={styles.statLabel}>{s.lastUpdateLabel}</Small>
      <Heading level={3} style={styles.statSmall} numberOfLines={1}>
        {data.summary.last_update
          ? formatShortDateTime(data.summary.last_update, timezone)
          : s.noUpdatesYet}
      </Heading>
    </Card>
  ) : null;

  const runningBlock = (showEmpty: boolean) =>
    kitchenOn ? (
      <RunningOrdersList
        data={running ?? { orders: [], total: '0' }}
        showEmpty={showEmpty}
        canAdd={can(permissions, 'orders.open')}
        canBill={can(permissions, 'orders.settle')}
      />
    ) : null;

  return (
    <AppShell active="sales">
      <Screen maxWidth={wide ? WORK_MAX_WIDTH : SALES_CONTENT_WIDTH}>
        {wide ? (
          <View style={styles.cols}>
            <View style={styles.colMain}>
              <View>
                <Heading level={1}>{s.title}</Heading>
                <Body style={styles.subtitle}>{s.subtitle}</Body>
              </View>

              {canRecord ? <SalesTop timezone={timezone} /> : null}

              {canRecord ? (
                <View style={styles.newBill}>
                  <Button
                    label={strings.todayHome.newBill}
                    variant="primary"
                    onPress={() =>
                      router.push(
                        kitchenOn ? '/orders/new?returnTo=sales' : '/invoices/new?returnTo=sales',
                      )
                    }
                  />
                  <View style={styles.newBillLinks}>
                    <Pressable
                      accessibilityRole="link"
                      onPress={() => router.push(`/record-sale?returnTo=sales&date=${date}`)}
                    >
                      <Small style={styles.newBillLink}>{strings.todayHome.recordManually}</Small>
                    </Pressable>
                    <Pressable
                      accessibilityRole="link"
                      onPress={() => router.push('/import-invoice?returnTo=sales')}
                    >
                      <Small style={styles.newBillLink}>{s.importInvoice}</Small>
                    </Pressable>
                  </View>
                </View>
              ) : null}

              {data?.summary ? (
                <>
                  <View style={styles.statRow}>
                    <Card style={styles.statCard}>
                      <Small style={styles.statLabel}>{s.today}</Small>
                      <Heading level={3}>{formatRupees(data.summary.sales_total)}</Heading>
                      <Small style={styles.statLabel}>{s.beforeTax}</Small>
                    </Card>
                    <Card style={styles.statCard}>
                      <Small style={styles.statLabel}>{s.itemsSold}</Small>
                      <Heading level={3}>{formatSoldQty(data.summary.items_sold)}</Heading>
                    </Card>
                    {wide ? lastUpdateCard : null}
                  </View>
                  {/* On a phone the date box has its own full-width row, so the date and time fit
                      on one line. */}
                  {wide ? null : lastUpdateCard}
                </>
              ) : null}

              {data && Number(data.summary.dues_outstanding ?? 0) > 0 ? (
                <View style={styles.statRow}>
                  <Card style={styles.statCard}>
                    <Small style={styles.statLabel}>
                      {strings.invoice.payment.split.duesOutstanding}
                    </Small>
                    <Heading level={3}>
                      {formatRupees(data.summary.dues_outstanding ?? '0')}
                    </Heading>
                  </Card>
                </View>
              ) : null}

              {data &&
              Number(data.summary.cash_kept ?? 0) + Number(data.summary.tips_total ?? 0) > 0 ? (
                <View style={styles.statRow}>
                  <Card style={styles.statCard}>
                    <Small style={styles.statLabel}>{s.cashKept}</Small>
                    <Heading level={3}>{formatRupees(data.summary.cash_kept ?? '0')}</Heading>
                  </Card>
                  <Card style={styles.statCard}>
                    <Small style={styles.statLabel}>{s.tipsNotRevenue}</Small>
                    <Heading level={3}>{formatRupees(data.summary.tips_total ?? '0')}</Heading>
                  </Card>
                </View>
              ) : null}

              <View style={styles.dateSwitcher}>
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel={s.changeDate}
                  style={styles.dateArrow}
                  onPress={() => setDate((d) => addDays(d, -1))}
                >
                  <Icon name="back" size={18} colour={colours.text} />
                </Pressable>
                <Small style={styles.dateLabel}>
                  {isToday ? s.todaysSales : formatDate(date, timezone)}
                </Small>
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel={s.changeDate}
                  style={[styles.dateArrow, isToday ? styles.dateArrowDisabled : null]}
                  disabled={isToday}
                  onPress={() => setDate((d) => addDays(d, 1))}
                >
                  <Icon
                    name="chevronRight"
                    size={18}
                    colour={isToday ? colours.muted : colours.text}
                  />
                </Pressable>
              </View>

              <View style={styles.toggle}>
                {(['summary', 'invoice'] as const).map((key) => (
                  <Pressable
                    key={key}
                    accessibilityRole="button"
                    accessibilityState={{ selected: view === key }}
                    style={[styles.toggleBtn, view === key ? styles.toggleBtnActive : null]}
                    onPress={() => setView(key)}
                  >
                    <Small style={view === key ? styles.toggleTextActive : styles.toggleText}>
                      {key === 'summary' ? s.dailySummary : s.byInvoice}
                    </Small>
                  </Pressable>
                ))}
              </View>

              {failed ? (
                <ReadError onRetry={load} loading={loading} />
              ) : loading ? (
                <SkeletonList count={3} height={60} />
              ) : data && data.orders.length === 0 ? (
                canRecord ? (
                  <EmptyState
                    icon="sales"
                    title={s.noSalesYet}
                    buttonLabel={s.empty.button}
                    onPress={() => router.push(`/record-sale?returnTo=sales&date=${date}`)}
                  />
                ) : (
                  <Body style={styles.subtitle}>{s.noSalesYet}</Body>
                )
              ) : view === 'summary' ? (
                <View style={styles.list}>
                  {(data?.items ?? []).map((item) => (
                    <DishRow
                      key={item.sell_item_id}
                      item={item}
                      timezone={timezone}
                      onOpenInvoice={openInvoice}
                    />
                  ))}
                </View>
              ) : (
                <View style={styles.list}>
                  <Pressable
                    accessibilityRole="button"
                    accessibilityState={{ selected: duesOnly }}
                    onPress={() => setDuesOnly((on) => !on)}
                    style={[styles.toggleBtn, duesOnly ? styles.toggleBtnActive : null]}
                  >
                    <Small style={duesOnly ? styles.toggleTextActive : styles.toggleText}>
                      {strings.invoice.payment.split.duesFilter}
                    </Small>
                  </Pressable>
                  {(data?.orders ?? [])
                    .filter((order) => !duesOnly || Number(order.balance_due ?? 0) > 0)
                    .map((order) => (
                      <OrderCard
                        key={`${order.kind}-${order.id}`}
                        order={order}
                        timezone={timezone}
                        canDelete={canDelete}
                        showTokens={kitchenOn}
                        onOpenInvoice={openInvoice}
                        onDelete={setOrderDelete}
                      />
                    ))}
                </View>
              )}
            </View>
            <View style={styles.colSide}>{runningBlock(true)}</View>
          </View>
        ) : (
          <>
            <View>
              <Heading level={1}>{s.title}</Heading>
              <Body style={styles.subtitle}>{s.subtitle}</Body>
            </View>

            {canRecord ? <SalesTop timezone={timezone} /> : null}

            {canRecord ? (
              <View style={styles.newBill}>
                <Button
                  label={strings.todayHome.newBill}
                  variant="primary"
                  onPress={() =>
                    router.push(
                      kitchenOn ? '/orders/new?returnTo=sales' : '/invoices/new?returnTo=sales',
                    )
                  }
                />
                <View style={styles.newBillLinks}>
                  <Pressable
                    accessibilityRole="link"
                    onPress={() => router.push(`/record-sale?returnTo=sales&date=${date}`)}
                  >
                    <Small style={styles.newBillLink}>{strings.todayHome.recordManually}</Small>
                  </Pressable>
                  <Pressable
                    accessibilityRole="link"
                    onPress={() => router.push('/import-invoice?returnTo=sales')}
                  >
                    <Small style={styles.newBillLink}>{s.importInvoice}</Small>
                  </Pressable>
                </View>
              </View>
            ) : null}

            {data?.summary ? (
              <>
                <View style={styles.statRow}>
                  <Card style={styles.statCard}>
                    <Small style={styles.statLabel}>{s.today}</Small>
                    <Heading level={3}>{formatRupees(data.summary.sales_total)}</Heading>
                    <Small style={styles.statLabel}>{s.beforeTax}</Small>
                  </Card>
                  <Card style={styles.statCard}>
                    <Small style={styles.statLabel}>{s.itemsSold}</Small>
                    <Heading level={3}>{formatSoldQty(data.summary.items_sold)}</Heading>
                  </Card>
                </View>
                {/* On a phone the date box has its own full-width row, so the date and time stay
                    on one line. */}
                {lastUpdateCard}
              </>
            ) : null}

            {data && Number(data.summary.dues_outstanding ?? 0) > 0 ? (
              <View style={styles.statRow}>
                <Card style={styles.statCard}>
                  <Small style={styles.statLabel}>
                    {strings.invoice.payment.split.duesOutstanding}
                  </Small>
                  <Heading level={3}>{formatRupees(data.summary.dues_outstanding ?? '0')}</Heading>
                </Card>
              </View>
            ) : null}

            {data &&
            Number(data.summary.cash_kept ?? 0) + Number(data.summary.tips_total ?? 0) > 0 ? (
              <View style={styles.statRow}>
                <Card style={styles.statCard}>
                  <Small style={styles.statLabel}>{s.cashKept}</Small>
                  <Heading level={3}>{formatRupees(data.summary.cash_kept ?? '0')}</Heading>
                </Card>
                <Card style={styles.statCard}>
                  <Small style={styles.statLabel}>{s.tipsNotRevenue}</Small>
                  <Heading level={3}>{formatRupees(data.summary.tips_total ?? '0')}</Heading>
                </Card>
              </View>
            ) : null}

            {runningBlock(false)}

            <View style={styles.dateSwitcher}>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={s.changeDate}
                style={styles.dateArrow}
                onPress={() => setDate((d) => addDays(d, -1))}
              >
                <Icon name="back" size={18} colour={colours.text} />
              </Pressable>
              <Small style={styles.dateLabel}>
                {isToday ? s.todaysSales : formatDate(date, timezone)}
              </Small>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={s.changeDate}
                style={[styles.dateArrow, isToday ? styles.dateArrowDisabled : null]}
                disabled={isToday}
                onPress={() => setDate((d) => addDays(d, 1))}
              >
                <Icon
                  name="chevronRight"
                  size={18}
                  colour={isToday ? colours.muted : colours.text}
                />
              </Pressable>
            </View>

            <View style={styles.toggle}>
              {(['summary', 'invoice'] as const).map((key) => (
                <Pressable
                  key={key}
                  accessibilityRole="button"
                  accessibilityState={{ selected: view === key }}
                  style={[styles.toggleBtn, view === key ? styles.toggleBtnActive : null]}
                  onPress={() => setView(key)}
                >
                  <Small style={view === key ? styles.toggleTextActive : styles.toggleText}>
                    {key === 'summary' ? s.dailySummary : s.byInvoice}
                  </Small>
                </Pressable>
              ))}
            </View>

            {failed ? (
              <ReadError onRetry={load} loading={loading} />
            ) : loading ? (
              <SkeletonList count={3} height={60} />
            ) : data && data.orders.length === 0 ? (
              canRecord ? (
                <EmptyState
                  icon="sales"
                  title={s.noSalesYet}
                  buttonLabel={s.empty.button}
                  onPress={() => router.push(`/record-sale?returnTo=sales&date=${date}`)}
                />
              ) : (
                <Body style={styles.subtitle}>{s.noSalesYet}</Body>
              )
            ) : view === 'summary' ? (
              <View style={styles.list}>
                {(data?.items ?? []).map((item) => (
                  <DishRow
                    key={item.sell_item_id}
                    item={item}
                    timezone={timezone}
                    onOpenInvoice={openInvoice}
                  />
                ))}
              </View>
            ) : (
              <View style={styles.list}>
                <Pressable
                  accessibilityRole="button"
                  accessibilityState={{ selected: duesOnly }}
                  onPress={() => setDuesOnly((on) => !on)}
                  style={[styles.toggleBtn, duesOnly ? styles.toggleBtnActive : null]}
                >
                  <Small style={duesOnly ? styles.toggleTextActive : styles.toggleText}>
                    {strings.invoice.payment.split.duesFilter}
                  </Small>
                </Pressable>
                {(data?.orders ?? [])
                  .filter((order) => !duesOnly || Number(order.balance_due ?? 0) > 0)
                  .map((order) => (
                    <OrderCard
                      key={`${order.kind}-${order.id}`}
                      order={order}
                      timezone={timezone}
                      canDelete={canDelete}
                      showTokens={kitchenOn}
                      onOpenInvoice={openInvoice}
                      onDelete={setOrderDelete}
                    />
                  ))}
              </View>
            )}
          </>
        )}
      </Screen>

      <ConfirmDialog
        visible={Boolean(orderDelete)}
        title={s.deleteEntryTitle}
        body={s.deleteEntryBody(orderDelete?.items.length ?? 0)}
        confirmLabel={s.deleteEntry}
        cancelLabel={s.keepIt}
        onConfirm={handleOrderDelete}
        onCancel={() => setOrderDelete(null)}
        confirmLoading={deleting}
      />
      <Toast
        message={toast}
        onHide={() => {
          setToast(null);
          if (params.saved || params.date) router.replace('/sales');
        }}
      />
    </AppShell>
  );
}

/** One dish for the whole day. Tap to see which orders it came from; an invoice contribution
 * opens that invoice, a manual one is just shown. No delete here. */
function DishRow({
  item,
  timezone,
  onOpenInvoice,
}: {
  item: SaleDayItem;
  timezone: string;
  onOpenInvoice: (invoiceId: number | string) => void;
}) {
  const [open, setOpen] = useState(false);
  return (
    <View style={styles.dish}>
      <Pressable
        accessibilityRole="button"
        accessibilityState={{ expanded: open }}
        accessibilityLabel={item.name}
        style={styles.row}
        onPress={() => setOpen((v) => !v)}
      >
        <View style={styles.rowMain}>
          <Body style={styles.rowName}>{item.name}</Body>
          <Small style={styles.rowMeta}>
            {s.soldQty(formatSoldQty(item.quantity))}
            {item.orders_count > 1 ? ` · ${s.inOrders(item.orders_count)}` : ''}
          </Small>
        </View>
        <Body style={styles.rowAmount}>{formatRupees(item.amount)}</Body>
        <Icon name={open ? 'chevronDown' : 'chevronRight'} size={18} colour={colours.muted} />
      </Pressable>
      {open ? (
        <View style={styles.contribs}>
          {item.contributions.map((c) => {
            const content = (
              <>
                <View style={styles.rowMain}>
                  <Body>{c.label}</Body>
                  <Small style={styles.rowMeta}>{formatDateTime(c.time, timezone)}</Small>
                </View>
                <Small style={styles.rowMeta}>{s.soldQty(formatSoldQty(c.quantity))}</Small>
                <Body style={styles.rowAmount}>{formatRupees(c.amount)}</Body>
              </>
            );
            return c.order_kind === 'invoice' ? (
              <Pressable
                key={`${c.order_kind}-${c.order_id}`}
                accessibilityRole="button"
                accessibilityLabel={`${s.openInvoice} ${c.label}`}
                style={styles.contribRow}
                onPress={() => onOpenInvoice(c.order_id)}
              >
                {content}
              </Pressable>
            ) : (
              <View key={`${c.order_kind}-${c.order_id}`} style={styles.contribRow}>
                {content}
              </View>
            );
          })}
        </View>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  cols: { flexDirection: 'row', alignItems: 'flex-start', gap: spacing.xl },
  colMain: { flex: 1, minWidth: 0, gap: spacing.lg },
  colSide: { width: 380 },
  statSmall: { fontSize: type.md },
  // On a phone the date box gets its own row, so the date and time stay on one line.
  newBill: { gap: spacing.xs },
  newBillLinks: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.md, minHeight: 32 },
  newBillLink: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  loading: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colours.background,
  },
  subtitle: {
    color: colours.muted,
  },
  statRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.md,
  },
  statCard: {
    flex: 1,
    gap: spacing.xs,
  },
  statLabel: {
    color: colours.muted,
  },
  toggle: {
    flexDirection: 'row',
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
    padding: 4,
  },
  toggleBtn: {
    flex: 1,
    minHeight: 44,
    alignItems: 'center',
    justifyContent: 'center',
    borderRadius: radii.pill,
  },
  toggleBtnActive: { backgroundColor: colours.primary },
  toggleText: { color: colours.text, fontFamily: fonts.bodyExtraBold },
  toggleTextActive: { color: colours.card, fontFamily: fonts.bodyExtraBold },
  dateSwitcher: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.md,
  },
  dateArrow: {
    width: 44,
    height: 44,
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.pill,
  },
  dateArrowDisabled: {
    opacity: 0.4,
  },
  dateLabel: {
    fontFamily: fonts.bodyExtraBold,
    minWidth: 120,
    textAlign: 'center',
  },
  list: {
    gap: spacing.sm,
  },
  dish: {
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    overflow: 'hidden',
  },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    minHeight: 60,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    gap: spacing.sm,
  },
  rowMain: {
    flex: 1,
    minWidth: 0,
    gap: 2,
  },
  rowName: {
    fontFamily: fonts.bodyExtraBold,
  },
  rowMeta: {
    color: colours.muted,
  },
  rowAmount: {
    fontFamily: fonts.bodyExtraBold,
  },
  contribs: {
    borderTopWidth: 1,
    borderTopColor: colours.mint,
    paddingHorizontal: spacing.md,
  },
  contribRow: {
    flexDirection: 'row',
    alignItems: 'center',
    minHeight: 52,
    paddingVertical: spacing.sm,
    gap: spacing.sm,
  },
});
