import { Redirect, useFocusEffect, useLocalSearchParams, useRouter } from 'expo-router';
import React, { useCallback, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';

import type { BestSellers } from '../../src/api/recipes';
import { useAuth } from '../../src/auth/AuthContext';
import { can } from '../../src/auth/permissions';
import { formatRupees } from '../../src/format';
import { strings } from '../../src/strings';
import { colours, fonts, radii, spacing } from '../../src/theme/tokens';
import {
  AppShell,
  Body,
  Button,
  Heading,
  Icon,
  NoAccess,
  ReadError,
  Screen,
  SkeletonList,
  Small,
} from '../../src/ui';
import { HOME_CONTENT_WIDTH, MIN_TOUCH_TARGET } from '../../src/ui/constants';

const s = strings.recipes.bestSellers;

/** R2 "Set up your best sellers": the ten dishes that matter most, how many have a recipe, and the
 * next one to do. From onboarding after the menu and from What you sell. */
export default function BestSellersScreen() {
  const router = useRouter();
  const { status, user, businesses, authedFetch } = useAuth();
  const business = businesses[0];
  const params = useLocalSearchParams<{ returnTo?: string }>();
  const returnTo = params.returnTo === 'onboarding' ? 'onboarding' : 'settings';

  const [data, setData] = useState<BestSellers | null>(null);
  const [failed, setFailed] = useState(false);
  const [loading, setLoading] = useState(true);

  const load = useCallback(() => {
    if (!business) return;
    setLoading(true);
    setFailed(false);
    authedFetch<BestSellers>(`/businesses/${business.id}/recipes/best-sellers/`)
      .then(setData)
      .catch(() => setFailed(true))
      .finally(() => setLoading(false));
  }, [business, authedFetch]);

  // Reload whenever the screen comes back into view (after a recipe card).
  useFocusEffect(load);

  if (status === 'bootstrapping') {
    return (
      <View style={styles.loading}>
        <ActivityIndicator color={colours.primary} />
      </View>
    );
  }
  if (status === 'signedOut' || !user) return <Redirect href="/login" />;
  if (!business) return <Redirect href="/home" />;
  if (!can(business.permissions ?? [], 'sellitems.manage')) {
    return (
      <AppShell active="settings">
        <Screen maxWidth={HOME_CONTENT_WIDTH}>
          <NoAccess />
        </Screen>
      </AppShell>
    );
  }

  const leave = () => router.replace(returnTo === 'settings' ? '/settings/sell' : '/setup/2');
  const todo = data ? data.dishes.filter((dish) => !dish.set_up) : [];
  const ordered = data?.next_dish_id
    ? [
        ...todo.filter((d) => d.id === data.next_dish_id),
        ...todo.filter((d) => d.id !== data.next_dish_id),
      ]
    : todo;
  const openCard = (ids: number[]) =>
    router.push(`/recipes/card?ids=${ids.join(',')}&returnTo=${returnTo}`);

  const header = data
    ? data.basis === 'sales' && data.top_share_pct !== null
      ? s.headerSales(data.total, data.top_share_pct, data.others)
      : s.headerNoSales(data.total, data.others)
    : '';
  const pct = data && data.total > 0 ? Math.round((data.done / data.total) * 100) : 0;

  return (
    <AppShell active="settings">
      <Screen
        maxWidth={HOME_CONTENT_WIDTH}
        bottomBar={
          data && data.total > 0 ? (
            <View style={styles.bottomBar}>
              {ordered.length > 0 ? (
                <Button
                  label={s.continueWith(ordered[0].name)}
                  onPress={() => openCard(ordered.map((d) => d.id))}
                />
              ) : (
                <Button label={s.allDone(data.total)} onPress={leave} />
              )}
              {returnTo === 'onboarding' && ordered.length > 0 ? (
                <Pressable accessibilityRole="link" onPress={leave} style={styles.laterLink}>
                  <Small style={styles.laterText}>{s.later}</Small>
                </Pressable>
              ) : null}
            </View>
          ) : undefined
        }
      >
        <Heading level={1}>{s.title}</Heading>
        {failed ? (
          <ReadError onRetry={load} loading={loading} />
        ) : loading && !data ? (
          <SkeletonList count={5} height={64} />
        ) : data && data.total === 0 ? (
          <Body style={styles.muted}>{s.empty}</Body>
        ) : data ? (
          <>
            <Body>{header}</Body>
            <View style={styles.progressWrap}>
              <View style={styles.track} accessibilityRole="progressbar">
                <View style={[styles.fill, { width: `${pct}%` }]} />
              </View>
              <Small style={styles.progressText}>{s.progress(data.done, data.total)}</Small>
            </View>
            <View style={styles.list}>
              {data.dishes.map((dish) => (
                <Pressable
                  key={dish.id}
                  accessibilityRole="button"
                  accessibilityLabel={`${dish.name}, ${dish.set_up ? s.done : s.setUp}`}
                  onPress={() =>
                    openCard([dish.id, ...todo.filter((d) => d.id !== dish.id).map((d) => d.id)])
                  }
                  style={[styles.row, dish.set_up && styles.rowDone]}
                >
                  <View style={styles.rowMain}>
                    <Body style={styles.name}>{dish.name}</Body>
                    <Small style={styles.muted}>
                      {dish.share_pct !== null
                        ? s.sharePct(dish.share_pct)
                        : data.basis === 'best_seller'
                          ? s.bestSeller
                          : s.onMenu}
                      {` · ${formatRupees(dish.price)}`}
                    </Small>
                  </View>
                  {dish.set_up ? (
                    <View style={styles.doneTag}>
                      <Icon name="success" size={16} colour={colours.card} strokeWidth={3} />
                      <Small style={styles.doneText}>{s.done}</Small>
                    </View>
                  ) : (
                    <Small style={styles.setUpLink}>{s.setUp}</Small>
                  )}
                </Pressable>
              ))}
            </View>
            <Pressable
              accessibilityRole="link"
              onPress={() => router.push('/recipes/sizes')}
              style={styles.sizesLink}
            >
              <Small style={styles.setUpLink}>{strings.recipes.sizesButton}</Small>
            </Pressable>
          </>
        ) : null}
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
  muted: { color: colours.muted },
  progressWrap: { gap: spacing.xs },
  track: {
    height: 10,
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
    overflow: 'hidden',
  },
  fill: { height: 10, borderRadius: radii.pill, backgroundColor: colours.primary },
  progressText: { fontFamily: fonts.bodyExtraBold },
  list: { gap: spacing.sm },
  row: {
    minHeight: MIN_TOUCH_TARGET + 12,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    backgroundColor: colours.card,
  },
  rowDone: { backgroundColor: colours.background },
  rowMain: { flex: 1, minWidth: 0 },
  name: { fontFamily: fonts.bodyExtraBold },
  doneTag: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
    borderRadius: radii.pill,
    backgroundColor: colours.primary,
  },
  doneText: { color: colours.card, fontFamily: fonts.bodyExtraBold },
  setUpLink: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  sizesLink: { minHeight: MIN_TOUCH_TARGET, justifyContent: 'center' },
  bottomBar: { gap: spacing.sm },
  laterLink: { minHeight: MIN_TOUCH_TARGET, alignItems: 'center', justifyContent: 'center' },
  laterText: {
    color: colours.primary,
    fontFamily: fonts.bodyExtraBold,
    textDecorationLine: 'underline',
  },
});
