import { Redirect, useRouter } from 'expo-router';
import React, { useCallback, useEffect, useState } from 'react';
import {
  ActivityIndicator,
  Pressable,
  ScrollView,
  StyleSheet,
  useWindowDimensions,
  View,
} from 'react-native';

import type { Invoice } from '../../src/api/invoices';
import { useKitchenOn } from '../../src/invoices/useKitchenOn';
import { TokenChips } from '../../src/orders/TokenChips';
import { useAuth } from '../../src/auth/AuthContext';
import { can } from '../../src/auth/permissions';
import { billDate } from '../../src/invoices/billText';
import { formatPaise, parseScaled } from '../../src/invoices/money';
import { modeLabel } from '../../src/invoices/PaymentPicker';
import { maskPhone } from '../../src/invoices/validate';
import { strings } from '../../src/strings';
import { colours, fonts, radii, spacing } from '../../src/theme/tokens';
import { Banner, Body, Button, Heading, Icon, NoAccess, Screen, Small } from '../../src/ui';
import { AppShell } from '../../src/ui/AppShell';
import { MIN_TOUCH_TARGET, WORK_MAX_WIDTH } from '../../src/ui/constants';
import {
  contentWidthFor,
  shellHasSideMenu,
  WORK_TWO_PANEL_MIN,
} from '../../src/orders/orderLayout';

const s = strings.invoice.manage;
const FORM_PATH = '/invoices/new';

type Filter = 'all' | 'posted' | 'void';
type PayFilter = 'any' | 'unpaid' | 'paid' | 'dues';
type SourceFilter = 'any' | 'created' | 'imported';
type Page = { count: number; next: string | null; results: Invoice[] };

const PAY_FILTERS: { key: PayFilter; label: string }[] = [
  { key: 'any', label: strings.invoice.payment.filterAny },
  { key: 'unpaid', label: strings.invoice.payment.filterUnpaid },
  { key: 'paid', label: strings.invoice.payment.filterPaid },
  { key: 'dues', label: strings.invoice.payment.split.duesFilter },
];

const SOURCE_FILTERS: { key: SourceFilter; label: string }[] = [
  { key: 'any', label: strings.importInvoice.list.anySource },
  { key: 'created', label: strings.importInvoice.list.createdHere },
  { key: 'imported', label: strings.importInvoice.list.fromBill },
];

const FILTERS: { key: Filter; label: string }[] = [
  { key: 'all', label: s.filterAll },
  { key: 'posted', label: s.filterActive },
  { key: 'void', label: s.filterVoided },
];

export default function RecentInvoices() {
  const router = useRouter();
  const { status, user, businesses, authedFetch } = useAuth();
  const business = businesses[0];
  const permissions = business?.permissions ?? [];

  const [filter, setFilter] = useState<Filter>('all');
  const [payFilter, setPayFilter] = useState<PayFilter>('any');
  const [sourceFilter, setSourceFilter] = useState<SourceFilter>('any');
  const kitchenOn = useKitchenOn();
  const [openTokens, setOpenTokens] = useState(false);
  const [rows, setRows] = useState<Invoice[]>([]);
  const [page, setPage] = useState(1);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const { width } = useWindowDimensions();
  const wide = contentWidthFor(width) >= WORK_TWO_PANEL_MIN;
  // From NAV_SIDE_BREAKPOINT up the side menu shows beside the screen (Sales is the nearest entry).
  const inShell = (screen: React.ReactElement) =>
    shellHasSideMenu(width) ? <AppShell active="sales">{screen}</AppShell> : screen;

  const businessId = business?.id;
  const load = useCallback(
    (nextPage: number, which: Filter, pay: PayFilter, source: SourceFilter, open: boolean) => {
      if (!businessId) return;
      setLoading(true);
      setFailed(false);
      const query =
        `page=${nextPage}` +
        (which === 'all' ? '' : `&status=${which}`) +
        (pay === 'any' ? '' : pay === 'dues' ? '&dues=1' : `&payment_status=${pay}`) +
        (source === 'any' ? '' : `&source=${source}`) +
        (open ? '&open_tokens=1' : '');
      authedFetch<Page>(`/businesses/${businessId}/invoices/?${query}`)
        .then((response) => {
          setRows((current) =>
            nextPage === 1 ? response.results : [...current, ...response.results],
          );
          setPage(nextPage);
          setHasMore(Boolean(response.next));
        })
        .catch(() => setFailed(true))
        .finally(() => setLoading(false));
    },
    [authedFetch, businessId],
  );

  useEffect(() => {
    setRows([]);
    load(1, filter, payFilter, sourceFilter, openTokens);
  }, [filter, payFilter, sourceFilter, openTokens, load]);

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
  if (!can(permissions, 'sales.create') || !business) {
    return (
      <Screen>
        <NoAccess />
      </Screen>
    );
  }

  const empty = !loading && !failed && rows.length === 0;

  const header = (
    <View style={styles.header}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Go back"
        onPress={() => router.replace(FORM_PATH)}
        style={styles.backBtn}
      >
        <Icon name="back" size={22} colour={colours.text} />
      </Pressable>
      <Heading level={2}>{s.listTitle}</Heading>
    </View>
  );

  const chipGroup = <K extends string>(
    list: { key: K; label: string }[],
    current: K,
    set: (key: K) => void,
  ) => (
    <View style={styles.chips}>
      {list.map((f) => {
        const active = f.key === current;
        return (
          <Pressable
            key={f.key}
            accessibilityRole="radio"
            accessibilityState={{ checked: active }}
            onPress={() => set(f.key)}
            style={[styles.chip, active ? styles.chipActive : null]}
          >
            <Small style={active ? styles.chipTextActive : styles.chipText}>{f.label}</Small>
          </Pressable>
        );
      })}
    </View>
  );

  const openTokensChip = kitchenOn ? (
    <Pressable
      accessibilityRole="radio"
      accessibilityState={{ checked: openTokens }}
      onPress={() => setOpenTokens((v) => !v)}
      style={[styles.chip, openTokens ? styles.chipActive : null]}
    >
      <Small style={openTokens ? styles.chipTextActive : styles.chipText}>
        {strings.orderBits.openTokensFilter}
      </Small>
    </Pressable>
  ) : null;

  const filters = (
    <>
      {chipGroup(FILTERS, filter, setFilter)}
      {chipGroup(PAY_FILTERS, payFilter, setPayFilter)}
      <View style={styles.chips}>
        {chipGroup(SOURCE_FILTERS, sourceFilter, setSourceFilter)}
        {openTokensChip}
      </View>
    </>
  );

  const failedBox = failed ? (
    <View style={styles.stack}>
      <Banner kind="error">{s.loadFailed}</Banner>
      <Button
        label={s.tryAgain}
        variant="secondary"
        onPress={() => load(1, filter, payFilter, sourceFilter, openTokens)}
      />
    </View>
  ) : null;

  const rowCards = rows.map((invoice) => (
    <InvoiceRow
      key={invoice.id}
      showOrder={kitchenOn}
      invoice={invoice}
      grid={wide}
      onPress={() => router.push(`/invoices/${invoice.id}`)}
    />
  ));

  const listFooter = (
    <>
      {loading ? <ActivityIndicator color={colours.primary} /> : null}
      {hasMore && !loading ? (
        <Button
          label={s.loadMore}
          variant="secondary"
          onPress={() => load(page + 1, filter, payFilter, sourceFilter, openTokens)}
        />
      ) : null}
      {empty ? (
        <View style={styles.empty}>
          <View style={styles.emptyIcon}>
            <Icon name="invoice" size={24} colour={colours.primary} />
          </View>
          <Body style={styles.title}>{s.emptyTitle}</Body>
          <Small style={styles.muted}>{s.emptyBody}</Small>
          <Button
            label={s.createInvoice}
            variant="primary"
            onPress={() => router.push(FORM_PATH)}
          />
        </View>
      ) : null}
    </>
  );

  if (wide) {
    // Desktop (docs/design/LAYOUT.md): the filters sit in one row and the list fills the rest of the
    // window and scrolls inside its own panel; rows fill the width in as many columns as fit.
    return inShell(
      <Screen fit maxWidth={WORK_MAX_WIDTH}>
        {header}
        <View style={styles.filterRow}>{filters}</View>
        <ScrollView style={styles.flex} contentContainerStyle={styles.listPanel}>
          {failedBox}
          <View style={styles.grid}>{rowCards}</View>
          {listFooter}
        </ScrollView>
      </Screen>,
    );
  }

  return inShell(
    <Screen>
      <View style={styles.page}>
        {header}
        <Small style={styles.muted}>{s.listSubtitle}</Small>
        {filters}
        {failedBox}
        {rowCards}
        {listFooter}
        <Button label={s.back} variant="secondary" onPress={() => router.replace(FORM_PATH)} />
      </View>
    </Screen>,
  );
}

function InvoiceRow({
  invoice,
  onPress,
  showOrder,
  grid,
}: {
  invoice: Invoice;
  onPress: () => void;
  showOrder: boolean;
  /** Desktop: the row is one cell of a multi-column grid. */
  grid?: boolean;
}) {
  const voided = invoice.status === 'void';
  const paid = invoice.payment_status === 'paid';
  const imported = invoice.source === 'imported';
  const il = strings.importInvoice.list;
  const meta = (
    imported
      ? [
          billDate(invoice.sale_date),
          paid
            ? `${strings.invoice.payment.paid} · ${modeLabel(invoice.payment_mode)}`
            : il.importedMeta,
        ]
      : [
          billDate(invoice.sale_date),
          invoice.customer_name || (invoice.customer_phone ? null : s.noCustomer),
          invoice.customer_phone ? maskPhone(invoice.customer_phone) : null,
        ]
  )
    .filter(Boolean)
    .join(' · ');
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={invoice.number}
      onPress={onPress}
      style={[styles.row, grid ? styles.rowGrid : null]}
    >
      <View style={styles.rowTop}>
        <Body style={[styles.title, styles.flex]}>
          {imported && invoice.bill_number_printed
            ? il.billRow(invoice.bill_number_printed)
            : invoice.gst_number || invoice.number}
        </Body>
        {invoice.document_type === 'tax_invoice' || invoice.document_type === 'bill_of_supply' ? (
          <View style={[styles.pill, styles.pillActive]}>
            <Small style={styles.pillActiveText}>
              {invoice.document_type === 'bill_of_supply'
                ? strings.gstInvoice.billOfSupply
                : strings.gstInvoice.taxInvoice}
            </Small>
          </View>
        ) : null}
        {imported ? (
          <View style={[styles.pill, styles.pillActive]}>
            <Small style={styles.pillActiveText}>{il.fromBill}</Small>
          </View>
        ) : null}
        {imported && invoice.partly_recorded ? (
          <View style={[styles.pill, styles.pillVoid]}>
            <Small style={styles.pillVoidText}>{il.partly}</Small>
          </View>
        ) : null}
        <View style={[styles.pill, voided ? styles.pillVoid : styles.pillActive]}>
          <Small style={voided ? styles.pillVoidText : styles.pillActiveText}>
            {voided && invoice.document_type !== 'customer_bill' && invoice.document_type
              ? strings.gstInvoice.cancelled
              : voided
                ? s.statusVoided
                : s.statusActive}
          </Small>
        </View>
        <View style={[styles.pill, paid ? styles.pillActive : styles.pillVoid]}>
          <Small style={paid ? styles.pillActiveText : styles.pillVoidText}>
            {paid
              ? strings.invoice.payment.paid
              : invoice.payment_status === 'part_paid'
                ? strings.invoice.payment.split.partPaidChip(
                    formatPaise(parseScaled(invoice.balance_due ?? '0', 2) ?? 0),
                  )
                : invoice.payment_status === 'on_tab'
                  ? strings.tabs.onTab
                  : strings.invoice.payment.unpaid}
          </Small>
        </View>
      </View>
      <Small style={styles.muted}>{meta}</Small>
      {showOrder && invoice.order_id ? (
        <>
          {invoice.order_label ? (
            <Small style={styles.muted}>{strings.orderBits.orderLine(invoice.order_label)}</Small>
          ) : null}
          <TokenChips tokens={invoice.tokens ?? []} />
        </>
      ) : null}
      <View style={styles.rowTop}>
        <Small style={[styles.muted, styles.flex]}>
          {imported && invoice.partly_recorded
            ? il.itemsOf(invoice.lines_recorded, invoice.lines_total)
            : s.itemCount(imported ? invoice.lines_recorded : invoice.lines.length)}
        </Small>
        <Body style={styles.title}>{formatPaise(parseScaled(invoice.total, 2) ?? 0)}</Body>
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  loading: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colours.background,
  },
  page: { gap: spacing.md },
  stack: { gap: spacing.sm },
  flex: { flex: 1, minWidth: 0 },
  header: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  backBtn: {
    width: MIN_TOUCH_TARGET,
    height: MIN_TOUCH_TARGET,
    alignItems: 'center',
    justifyContent: 'center',
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
  },
  muted: { color: colours.muted },
  title: { fontFamily: fonts.bodyExtraBold },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  chip: {
    minHeight: 44,
    paddingHorizontal: spacing.lg,
    justifyContent: 'center',
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
  },
  chipActive: { backgroundColor: colours.primary },
  chipText: { color: colours.text, fontFamily: fonts.bodyExtraBold },
  chipTextActive: { color: colours.card, fontFamily: fonts.bodyExtraBold },
  row: {
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.lg,
    padding: spacing.md,
    gap: spacing.xs,
    backgroundColor: colours.card,
  },
  filterRow: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: spacing.lg },
  listPanel: { gap: spacing.md, paddingBottom: spacing.md },
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.md },
  rowGrid: { flexGrow: 1, flexBasis: 340, minWidth: 300, maxWidth: 560 },
  rowTop: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  pill: {
    minHeight: 24,
    justifyContent: 'center',
    paddingHorizontal: spacing.sm,
    borderRadius: radii.pill,
  },
  pillActive: { backgroundColor: colours.mint },
  pillActiveText: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  pillVoid: { backgroundColor: colours.background, borderWidth: 1, borderColor: colours.warning },
  pillVoidText: { color: colours.warning, fontFamily: fonts.bodyExtraBold },
  empty: { alignItems: 'center', gap: spacing.sm, paddingVertical: spacing.xl },
  emptyIcon: {
    width: 48,
    height: 48,
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
