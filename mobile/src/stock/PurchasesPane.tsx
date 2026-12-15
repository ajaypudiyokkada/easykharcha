import { useRouter } from 'expo-router';
import React, { useCallback, useEffect, useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import type { Purchase, PurchaseListResponse } from '../api/purchases';
import { useAuth } from '../auth/AuthContext';
import { formatDateTime, formatRupees } from '../format';
import { strings } from '../strings';
import { colours, fonts, radii, spacing, type } from '../theme/tokens';
import { Body, Card, EmptyState, Heading, ReadError, SkeletonList, Small } from '../ui';

const s = strings.buy;

type Props = {
  /** Server-side search text from the Stock screen's one search box. */
  search: string;
  /** Bump to reload (after a purchase is saved). */
  refreshKey: number;
  canRecord: boolean;
  onRecord: () => void;
};

/** The Purchases chip of the Stock tab: today / 7-day / supplier numbers and the recent purchases
 * (this was the Buy screen before Today and daily-flow navigation moved it under Stock). */
export function PurchasesPane({ search, refreshKey, canRecord, onRecord }: Props) {
  const router = useRouter();
  const { businesses, authedFetch } = useAuth();
  const business = businesses[0];
  const [data, setData] = useState<PurchaseListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);

  const load = useCallback(() => {
    if (!business) return;
    setLoading(true);
    setFailed(false);
    const query = search.trim() ? `?search=${encodeURIComponent(search.trim())}` : '';
    authedFetch<PurchaseListResponse>(`/businesses/${business.id}/purchases/${query}`)
      .then(setData)
      .catch(() => setFailed(true))
      .finally(() => setLoading(false));
  }, [business, search, authedFetch]);

  useEffect(() => {
    load();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [load, refreshKey]);

  return (
    <View style={styles.pane}>
      {data ? (
        <View style={styles.statRow}>
          <Card style={styles.statCard}>
            <Small style={styles.statLabel}>{s.today}</Small>
            <Heading level={3}>{formatRupees(data.summary.bought_today)}</Heading>
          </Card>
          <Card style={styles.statCard}>
            <Small style={styles.statLabel}>{s.last7Days}</Small>
            <Heading level={3}>{formatRupees(data.summary.last_7_days)}</Heading>
          </Card>
          <Card style={styles.statCard}>
            <Small style={styles.statLabel}>{s.suppliers}</Small>
            <Heading level={3}>{data.summary.supplier_count}</Heading>
          </Card>
        </View>
      ) : null}

      {failed ? (
        <ReadError onRetry={load} loading={loading} />
      ) : loading ? (
        <SkeletonList count={3} height={76} />
      ) : data && data.results.length > 0 ? (
        <View style={styles.list}>
          <Small style={styles.sectionLabel}>{s.recentPurchases}</Small>
          {data.results.map((purchase) => (
            <PurchaseRow
              key={purchase.id}
              purchase={purchase}
              timezone={business?.timezone ?? 'Asia/Kolkata'}
              onPress={() => router.push(`/buy/${purchase.id}`)}
            />
          ))}
        </View>
      ) : canRecord ? (
        <EmptyState
          icon="buy"
          title={s.empty.message}
          buttonLabel={s.empty.button}
          onPress={onRecord}
        />
      ) : (
        <Body style={styles.muted}>{s.empty.message}</Body>
      )}
    </View>
  );
}

function PurchaseRow({
  purchase,
  timezone,
  onPress,
}: {
  purchase: Purchase;
  timezone: string;
  onPress: () => void;
}) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={purchase.supplier_name ?? strings.buy.title}
      onPress={onPress}
      style={styles.row}
    >
      <View style={styles.rowMain}>
        <Body style={styles.rowSupplier}>{purchase.supplier_name ?? strings.buy.title}</Body>
        <Small style={styles.rowMeta}>
          {formatDateTime(purchase.purchase_date_time, timezone)} ·{' '}
          {strings.buy.itemsCount(purchase.lines.length)}
        </Small>
      </View>
      <Body style={styles.rowAmount}>{formatRupees(purchase.total_amount)}</Body>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  pane: { gap: spacing.md },
  muted: { color: colours.muted },
  statRow: { flexDirection: 'row', gap: spacing.md },
  statCard: { flex: 1, gap: spacing.xs },
  statLabel: { color: colours.muted },
  list: { gap: spacing.sm },
  sectionLabel: { color: colours.muted, fontFamily: fonts.bodyExtraBold },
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
  rowMain: { flex: 1, gap: 2 },
  rowSupplier: { fontFamily: fonts.bodyExtraBold },
  rowMeta: { color: colours.muted },
  rowAmount: { fontFamily: fonts.bodyExtraBold, fontSize: type.md },
});
