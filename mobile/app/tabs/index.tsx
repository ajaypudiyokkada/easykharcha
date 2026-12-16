import { Redirect, useRouter } from 'expo-router';
import React, { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';

import type { TabList } from '../../src/api/tabs';
import { useAuth } from '../../src/auth/AuthContext';
import { can } from '../../src/auth/permissions';
import { formatDate, formatRupees } from '../../src/format';
import { strings } from '../../src/strings';
import { useGuestTabs } from '../../src/tabs/useGuestTabsOn';
import { colours, fonts, radii, spacing } from '../../src/theme/tokens';
import { AppShell, Body, Heading, Icon, NoAccess, ReadError, Screen, Small } from '../../src/ui';
import { HOME_CONTENT_WIDTH, MIN_TOUCH_TARGET } from '../../src/ui/constants';

const s = strings.tabs;

/** Open tabs: guest, room, number of bills, balance and oldest bill date, oldest first. */
export default function OpenTabs() {
  const router = useRouter();
  const { status, user, businesses, authedFetch } = useAuth();
  const business = businesses[0];
  const allowed = Boolean(business && can(business.permissions ?? [], 'sales.create'));
  const { on: tabsOn, loaded: tabsLoaded } = useGuestTabs(allowed);
  const [data, setData] = useState<TabList | null>(null);
  const [failed, setFailed] = useState(false);

  const load = useCallback(() => {
    if (!business) return;
    setFailed(false);
    authedFetch<TabList>(`/businesses/${business.id}/tabs/`)
      .then(setData)
      .catch(() => setFailed(true));
  }, [authedFetch, business]);
  useEffect(() => {
    if (allowed && tabsOn) load();
  }, [allowed, tabsOn, load]);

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
      <AppShell active="sales">
        <Screen maxWidth={HOME_CONTENT_WIDTH}>
          <NoAccess />
        </Screen>
      </AppShell>
    );
  }
  if (tabsLoaded && !tabsOn) return <Redirect href="/sales" />;

  return (
    <AppShell active="sales">
      <Screen maxWidth={HOME_CONTENT_WIDTH}>
        <View style={styles.header}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Go back"
            onPress={() => router.replace('/sales')}
            style={styles.backBtn}
          >
            <Icon name="back" size={22} colour={colours.text} />
          </Pressable>
          <Heading level={2}>{s.openTabs}</Heading>
        </View>
        {failed ? (
          <ReadError onRetry={load} loading={false} />
        ) : !data ? (
          <ActivityIndicator color={colours.primary} />
        ) : data.results.length === 0 ? (
          <Body style={styles.muted}>{s.noTabs}</Body>
        ) : (
          <View style={styles.list}>
            {data.results.map((tab) => (
              <Pressable
                key={tab.id}
                accessibilityRole="button"
                accessibilityLabel={`${tab.guest.name}, ${tab.number}`}
                onPress={() => router.push(`/tabs/${tab.id}` as never)}
                style={styles.row}
              >
                <View style={styles.rowText}>
                  <Body style={styles.bold}>{tab.guest.name}</Body>
                  <Small style={styles.muted}>
                    {[
                      tab.guest.room_ref,
                      s.billCount(tab.bill_count),
                      tab.oldest_bill_date
                        ? s.oldestBill(formatDate(tab.oldest_bill_date, business.timezone))
                        : '',
                    ]
                      .filter(Boolean)
                      .join(' · ')}
                  </Small>
                </View>
                <Body style={styles.bold}>{formatRupees(tab.balance)}</Body>
              </Pressable>
            ))}
          </View>
        )}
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
  header: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  backBtn: {
    width: MIN_TOUCH_TARGET,
    height: MIN_TOUCH_TARGET,
    alignItems: 'center',
    justifyContent: 'center',
  },
  list: { gap: spacing.sm },
  row: {
    minHeight: MIN_TOUCH_TARGET,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
    padding: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    backgroundColor: colours.card,
  },
  rowText: { flex: 1, minWidth: 0 },
  bold: { fontFamily: fonts.bodyExtraBold },
  muted: { color: colours.muted },
});
