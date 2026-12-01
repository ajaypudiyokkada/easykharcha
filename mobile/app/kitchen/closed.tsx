import { Redirect, useFocusEffect, useRouter } from 'expo-router';
import React, { useCallback, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';

import { ApiError } from '../../src/api/client';
import type { ClosedToday } from '../../src/api/kitchen';
import { useAuth } from '../../src/auth/AuthContext';
import { can } from '../../src/auth/permissions';
import { formatTimeOnly } from '../../src/format';
import { refreshKitchenCount } from '../../src/kitchen/kitchenStore';
import { strings } from '../../src/strings';
import { colours, fonts, radii, spacing } from '../../src/theme/tokens';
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
import { MIN_TOUCH_TARGET } from '../../src/ui/constants';

const s = strings.kitchen;
const c = strings.kitchen.closed;

export default function ClosedTodayScreen() {
  const router = useRouter();
  const { status, user, businesses, authedFetch } = useAuth();
  const business = businesses[0];
  const allowed = can(business?.permissions ?? [], 'kitchen.use');
  // The server only lets the Owner and a Manager reopen any time; so only they are offered it.
  const canReopen = business?.role === 'owner' || business?.role === 'manager';
  const timezone = business?.timezone ?? 'Asia/Kolkata';
  const businessId = business?.id;

  const [data, setData] = useState<ClosedToday | null>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [rowError, setRowError] = useState<Record<number, string>>({});
  const [busy, setBusy] = useState<number | null>(null);

  const load = useCallback(() => {
    if (!businessId) return;
    authedFetch<ClosedToday>(`/businesses/${businessId}/kitchen/tokens/closed-today/`)
      .then((row) => {
        setData(row);
        setFailed(null);
      })
      .catch((err) =>
        setFailed(err instanceof ApiError && err.code === 'KITCHEN_OFF' ? s.off : s.loadFailed),
      );
  }, [authedFetch, businessId]);

  useFocusEffect(
    useCallback(() => {
      load();
    }, [load]),
  );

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

  async function reopen(id: number) {
    setBusy(id);
    setRowError((current) => ({ ...current, [id]: '' }));
    try {
      await authedFetch(`/businesses/${bid}/kitchen/tokens/${id}/reopen/`, { method: 'POST' });
      load();
      void refreshKitchenCount(bid, authedFetch);
    } catch {
      setRowError((current) => ({ ...current, [id]: c.reopenFailed }));
    } finally {
      setBusy(null);
    }
  }

  return (
    <AppShell active="kitchen">
      <Screen>
        <View style={styles.page}>
          <View style={styles.header}>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={s.back}
              onPress={() => router.replace('/kitchen')}
              style={styles.backBtn}
            >
              <Icon name="back" size={22} colour={colours.text} />
            </Pressable>
            <Heading level={2}>{c.title}</Heading>
          </View>

          {failed ? (
            <View style={styles.gap}>
              <Banner kind="error">{failed}</Banner>
              <Button label={s.retry} variant="secondary" onPress={load} />
            </View>
          ) : null}

          {data ? (
            <View style={styles.summary}>
              <Body style={styles.bold}>{c.doneCount(data.count)}</Body>
              {data.average_minutes !== null ? (
                <Small style={styles.muted}>{c.average(data.average_minutes)}</Small>
              ) : null}
            </View>
          ) : null}

          {data && data.tokens.length === 0 ? <Body style={styles.muted}>{c.empty}</Body> : null}

          {data?.tokens.map((row) => (
            <View key={row.id} style={styles.row}>
              <Body style={styles.token}>{row.display}</Body>
              <View style={styles.flex}>
                <Body style={styles.bold} numberOfLines={1}>
                  {row.order_label}
                </Body>
                <Small style={styles.muted}>
                  {c.row(
                    formatTimeOnly(row.closed_at, timezone),
                    row.minutes_taken,
                    row.closed_by_name ?? '',
                  )}
                </Small>
                {rowError[row.id] ? (
                  <Small style={styles.errorText}>{rowError[row.id]}</Small>
                ) : null}
              </View>
              {canReopen ? (
                <Button
                  label={c.reopen}
                  variant="secondary"
                  onPress={() => void reopen(row.id)}
                  disabled={busy === row.id}
                />
              ) : null}
            </View>
          ))}
        </View>
      </Screen>
    </AppShell>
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
  gap: { gap: spacing.sm },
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
  summary: { gap: 2 },
  muted: { color: colours.muted },
  bold: { fontFamily: fonts.bodyExtraBold },
  errorText: { color: colours.danger, fontFamily: fonts.bodyExtraBold },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    padding: spacing.md,
    backgroundColor: colours.card,
    flexWrap: 'wrap',
  },
  token: { fontFamily: fonts.headingBold, fontSize: 24 },
});
