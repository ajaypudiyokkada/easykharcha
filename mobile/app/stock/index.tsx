import { Redirect, useLocalSearchParams, useRouter } from 'expo-router';
import React, { useCallback, useEffect, useState } from 'react';
import {
  ActivityIndicator,
  Pressable,
  ScrollView,
  StyleSheet,
  useWindowDimensions,
  View,
} from 'react-native';

import type { LowStockListResponse, LowStockRow, StockItem } from '../../src/api/stock';
import { useAuth } from '../../src/auth/AuthContext';
import { can } from '../../src/auth/permissions';
import { formatDate, formatQtyPlural, formatRupees } from '../../src/format';
import { contentWidthFor } from '../../src/orders/orderLayout';
import { RecordPurchaseSheet } from '../../src/screens/RecordPurchaseSheet';
import { PurchasesPane } from '../../src/stock/PurchasesPane';
import { needsFirstCount, onHandHint, onHandLabel } from '../../src/stock/onHand';
import { strings } from '../../src/strings';
import { colours, fonts, radii, spacing } from '../../src/theme/tokens';
import {
  AppShell,
  Body,
  Button,
  EmptyState,
  Heading,
  NoAccess,
  ReadError,
  Screen,
  SkeletonList,
  Small,
  TextField,
  Toast,
} from '../../src/ui';
import { HOME_CONTENT_WIDTH, WORK_MAX_WIDTH } from '../../src/ui/constants';

const s = strings.stock;

type Filter = 'all' | 'low' | 'purchases' | 'shopping';

function filterFromParam(value: string | undefined): Filter {
  return value === 'low' || value === 'purchases' || value === 'shopping' ? value : 'all';
}

export default function Stock() {
  const router = useRouter();
  const { width: windowWidth } = useWindowDimensions();
  // A laptop (content from 1000px) shows the items as a 2 or 3 column grid instead of one narrow list.
  const contentWidth = contentWidthFor(windowWidth);
  const columns = contentWidth >= 1250 ? 3 : contentWidth >= 1000 ? 2 : 1;
  const params = useLocalSearchParams<{ filter?: string }>();
  const { status, user, businesses, authedFetch } = useAuth();
  const business = businesses[0];
  const permissions = business?.permissions ?? [];
  const canCount = can(permissions, 'counts.create');
  const canRecord = can(permissions, 'purchases.create');
  const canSeePurchases = can(permissions, 'purchases.view');
  const canSeeLow = can(permissions, 'stock.low_stock_view');

  const [items, setItems] = useState<StockItem[] | null>(null);
  const [lowRows, setLowRows] = useState<LowStockRow[]>([]);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [search, setSearch] = useState('');
  const [filter, setFilter] = useState<Filter>(filterFromParam(params.filter));
  const [sheetVisible, setSheetVisible] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const [toast, setToast] = useState<string | null>(null);

  // A link to /stock?filter=purchases (the old Buy route, the phone's Buy history) lands on that chip.
  useEffect(() => {
    setFilter(filterFromParam(params.filter));
  }, [params.filter]);

  const load = useCallback(() => {
    if (!business) return;
    setLoading(true);
    setFailed(false);
    authedFetch<StockItem[]>(`/businesses/${business.id}/stock-items/`)
      .then(setItems)
      .catch(() => setFailed(true))
      .finally(() => setLoading(false));
    if (canSeeLow) {
      authedFetch<LowStockListResponse>(`/businesses/${business.id}/stock/low-stock/`)
        .then((response) => setLowRows(response.results))
        .catch(() => {});
    }
  }, [business, authedFetch, canSeeLow]);

  useEffect(() => {
    load();
  }, [load]);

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
  if (!can(permissions, 'stock.view')) {
    return (
      <AppShell active="stock">
        <Screen maxWidth={HOME_CONTENT_WIDTH}>
          <NoAccess />
        </Screen>
      </AppShell>
    );
  }

  const needle = search.trim().toLowerCase();
  const lowIds = new Set(lowRows.map((row) => row.stock_item));
  const filtered = (items ?? []).filter(
    (item) => item.name.toLowerCase().includes(needle) && (filter !== 'low' || lowIds.has(item.id)),
  );
  const shopping = lowRows.filter((row) => row.name.toLowerCase().includes(needle));
  const timezone = business?.timezone ?? 'Asia/Kolkata';
  const chips: { key: Filter; label: string }[] = [
    { key: 'all', label: s.filters.all },
    ...(canSeeLow ? [{ key: 'low' as const, label: s.filters.low }] : []),
    ...(canSeePurchases ? [{ key: 'purchases' as const, label: s.filters.purchases }] : []),
    ...(canSeeLow ? [{ key: 'shopping' as const, label: s.filters.shopping }] : []),
  ];

  return (
    <AppShell active="stock">
      <Screen maxWidth={columns > 1 ? WORK_MAX_WIDTH : HOME_CONTENT_WIDTH}>
        <View>
          <Heading level={1}>{s.title}</Heading>
          <Body style={styles.subtitle}>{s.subtitle}</Body>
        </View>

        {canCount || canRecord ? (
          <View style={[styles.topActions, columns > 1 ? styles.topActionsRow : null]}>
            {canCount ? (
              <View style={columns > 1 ? styles.topAction : undefined}>
                <Button
                  label={s.countStock}
                  variant="primary"
                  onPress={() => router.push('/count')}
                />
              </View>
            ) : null}
            {canRecord ? (
              <View style={columns > 1 ? styles.topAction : undefined}>
                <Button
                  label={s.recordPurchase}
                  variant={canCount ? 'secondary' : 'primary'}
                  onPress={() => setSheetVisible(true)}
                />
              </View>
            ) : null}
          </View>
        ) : null}

        <ScrollView
          horizontal
          showsHorizontalScrollIndicator={false}
          contentContainerStyle={styles.chips}
        >
          {chips.map((chip) => (
            <Pressable
              key={chip.key}
              accessibilityRole="button"
              accessibilityState={{ selected: filter === chip.key }}
              onPress={() => setFilter(chip.key)}
              style={[styles.chip, filter === chip.key ? styles.chipActive : null]}
            >
              <Small style={filter === chip.key ? styles.chipTextActive : styles.chipText}>
                {chip.label}
              </Small>
            </Pressable>
          ))}
        </ScrollView>

        <TextField
          label={s.searchPlaceholder}
          value={search}
          onChangeText={setSearch}
          clearable
          placeholder={s.searchPlaceholder}
        />

        {filter === 'purchases' ? (
          <PurchasesPane
            search={search}
            refreshKey={refreshKey}
            canRecord={canRecord}
            onRecord={() => setSheetVisible(true)}
          />
        ) : failed ? (
          <ReadError onRetry={load} loading={loading} />
        ) : loading ? (
          <SkeletonList count={3} height={72} />
        ) : filter === 'shopping' ? (
          shopping.length > 0 ? (
            <View style={columns > 1 ? styles.grid : styles.list}>
              {shopping.map((row) => (
                <View key={row.stock_item} style={[styles.row, cellStyle(columns)]}>
                  <View style={styles.rowMain}>
                    <Body style={styles.rowName}>{row.name}</Body>
                    <Small style={styles.rowMeta}>
                      {s.lowStock.estimateLabel(row.estimated_stock_now, row.unit)}
                    </Small>
                  </View>
                  <Small style={styles.rowPrice}>
                    {s.lowStock.suggestedOrderLabel(row.suggested_order_qty, row.unit)}
                  </Small>
                </View>
              ))}
            </View>
          ) : (
            <Body style={styles.subtitle}>{s.nothingLow}</Body>
          )
        ) : filtered.length > 0 ? (
          <View style={columns > 1 ? styles.grid : styles.list}>
            {columns > 1 ? null : <Small style={styles.sectionLabel}>{s.stockItems}</Small>}
            {filtered.map((item) => (
              <Pressable
                key={item.id}
                accessibilityRole="button"
                accessibilityLabel={item.name}
                onPress={() => router.push(`/stock/${item.id}`)}
                style={[styles.row, cellStyle(columns)]}
              >
                <View style={styles.rowMain}>
                  <Body style={styles.rowName}>{item.name}</Body>
                  <Small style={styles.rowQty}>{onHandLabel(item)}</Small>
                  {onHandHint(item) ? (
                    <Small style={styles.rowMeta}>{onHandHint(item)}</Small>
                  ) : null}
                  {item.last_counted_qty ? (
                    <Small style={styles.rowMeta}>
                      {s.lastCounted(formatQtyPlural(item.last_counted_qty, item.unit))}
                    </Small>
                  ) : null}
                  {item.usual_price_per_major_unit ? (
                    <Small style={styles.rowMeta}>
                      {s.usualPrice(formatRupees(item.usual_price_per_major_unit))}
                    </Small>
                  ) : null}
                </View>
                <View style={styles.rowSide}>
                  {lowIds.has(item.id) ? <Small style={styles.lowBadge}>{s.lowBadge}</Small> : null}
                  {item.last_purchased_at ? (
                    <Small style={styles.rowMeta}>
                      {formatDate(item.last_purchased_at, timezone)}
                    </Small>
                  ) : null}
                  {needsFirstCount(item) && canCount ? (
                    <Pressable
                      accessibilityRole="link"
                      accessibilityLabel={`${s.countLink} ${item.name}`}
                      onPress={() => router.push(`/count?item=${item.id}`)}
                    >
                      <Small style={styles.countLink}>{s.countLink}</Small>
                    </Pressable>
                  ) : null}
                </View>
              </Pressable>
            ))}
          </View>
        ) : filter === 'low' ? (
          <Body style={styles.subtitle}>{s.nothingLow}</Body>
        ) : (
          <EmptyState
            icon="stock"
            title={s.empty}
            buttonLabel={strings.comingSoon.goHome}
            onPress={() => router.replace('/home')}
          />
        )}
      </Screen>

      <RecordPurchaseSheet
        visible={sheetVisible}
        onClose={() => setSheetVisible(false)}
        onSaved={() => {
          setSheetVisible(false);
          setToast(strings.purchase.savedToast);
          setRefreshKey((key) => key + 1);
          load();
        }}
      />
      <Toast message={toast} onHide={() => setToast(null)} />
    </AppShell>
  );
}

/** A grid cell: its share of the row, with the gap built into its margin. */
function cellStyle(columns: number) {
  return columns > 1 ? { width: `${100 / columns - 1.5}%` as const } : null;
}

const styles = StyleSheet.create({
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  loading: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colours.background,
  },
  subtitle: {
    color: colours.muted,
  },
  topActions: { gap: spacing.sm },
  // On a laptop the two buttons sit side by side.
  topActionsRow: { flexDirection: 'row' },
  topAction: { flex: 1 },
  chips: { flexDirection: 'row', gap: spacing.sm, paddingVertical: spacing.xs },
  chip: {
    minHeight: 40,
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.pill,
    backgroundColor: colours.card,
  },
  chipActive: { backgroundColor: colours.primary, borderColor: colours.primary },
  chipText: { color: colours.text, fontFamily: fonts.bodyExtraBold },
  chipTextActive: { color: colours.card, fontFamily: fonts.bodyExtraBold },
  rowQty: { fontFamily: fonts.bodyExtraBold },
  lowBadge: { color: colours.warning, fontFamily: fonts.bodyExtraBold },
  list: {
    gap: spacing.sm,
  },
  sectionLabel: {
    color: colours.muted,
    fontFamily: fonts.bodyExtraBold,
  },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    minHeight: 60,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
  },
  rowMain: {
    flex: 1,
    gap: 2,
  },
  rowName: {
    fontFamily: fonts.bodyExtraBold,
  },
  rowMeta: {
    color: colours.muted,
  },
  countLink: {
    color: colours.primary,
    fontFamily: fonts.bodyExtraBold,
    textDecorationLine: 'underline',
  },
  rowSide: {
    alignItems: 'flex-end',
    gap: 2,
  },
  rowPrice: {
    fontFamily: fonts.bodyExtraBold,
  },
});
