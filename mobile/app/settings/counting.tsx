import { Redirect, useFocusEffect, useRouter } from 'expo-router';
import React, { useCallback, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';

import type { BusinessSettings } from '../../src/api/business';
import type { StockItem } from '../../src/api/stock';
import { useAuth } from '../../src/auth/AuthContext';
import { can } from '../../src/auth/permissions';
import { strings } from '../../src/strings';
import { colours, fonts, radii, spacing } from '../../src/theme/tokens';
import {
  AppShell,
  Body,
  Banner,
  Heading,
  Icon,
  NoAccess,
  ReadError,
  Screen,
  Small,
  Toggle,
} from '../../src/ui';
import { HOME_CONTENT_WIDTH, MIN_TOUCH_TARGET } from '../../src/ui/constants';

const s = strings.countingSetup;

/** Settings › Counting: which day lists every item, spot checks, and the two lists behind counting
 * (daily items and storage areas). Each choice saves as soon as it is tapped. */
export default function CountingSettings() {
  const router = useRouter();
  const { status, user, businesses, authedFetch } = useAuth();
  const business = businesses[0];
  const [settings, setSettings] = useState<BusinessSettings | null>(null);
  const [daily, setDaily] = useState<number | null>(null);
  const [failed, setFailed] = useState(false);
  const [note, setNote] = useState<string | null>(null);
  // "A short daily list" is only chosen here; the mode switches when the picker is saved.
  const [wantsShort, setWantsShort] = useState(false);

  const load = useCallback(() => {
    if (!business) return;
    setFailed(false);
    authedFetch<BusinessSettings>(`/businesses/${business.id}/settings/`)
      .then(setSettings)
      .catch(() => setFailed(true));
    authedFetch<StockItem[]>(`/businesses/${business.id}/stock-items/`)
      .then((items) => setDaily(items.filter((i) => i.count_frequency === 'daily').length))
      .catch(() => {});
  }, [business, authedFetch]);

  // Back from the daily-items picker the mode may have switched: load again.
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
  if (!can(business.permissions ?? [], 'settings.manage')) {
    return (
      <AppShell active="settings">
        <Screen maxWidth={HOME_CONTENT_WIDTH}>
          <NoAccess />
        </Screen>
      </AppShell>
    );
  }

  async function change(patch: Partial<BusinessSettings>) {
    if (!settings) return;
    const before = settings;
    setSettings({ ...settings, ...patch });
    try {
      await authedFetch(`/businesses/${business!.id}/settings/`, { method: 'PATCH', body: patch });
      setNote(s.saved);
    } catch {
      setSettings(before);
      setNote(s.failed);
    }
  }

  function chips<T extends number>(
    options: readonly T[],
    value: number,
    label: (v: T) => string,
    onPick: (v: T) => void,
  ) {
    return (
      <View style={styles.chips}>
        {options.map((option) => (
          <Pressable
            key={option}
            accessibilityRole="radio"
            accessibilityState={{ selected: value === option }}
            onPress={() => onPick(option)}
            style={[styles.chip, value === option && styles.chipOn]}
          >
            <Small style={styles.chipText}>{label(option)}</Small>
          </Pressable>
        ))}
      </View>
    );
  }

  const chosen = wantsShort ? 'short' : (settings?.count_mode ?? 'full');

  return (
    <AppShell active="settings">
      <Screen maxWidth={HOME_CONTENT_WIDTH}>
        <Heading level={1}>{s.title}</Heading>
        {note ? <Banner kind={note === s.saved ? 'success' : 'error'}>{note}</Banner> : null}
        {failed ? (
          <ReadError onRetry={load} loading={false} />
        ) : !settings ? (
          <ActivityIndicator color={colours.primary} />
        ) : (
          <>
            <View style={styles.box}>
              <Body style={styles.bold}>{s.modeTitle}</Body>
              {(
                [
                  ['full', s.modeFull, s.modeFullSub],
                  ['short', s.modeShort, s.modeShortSub],
                ] as const
              ).map(([mode, label, sub]) => (
                <Pressable
                  key={mode}
                  accessibilityRole="radio"
                  accessibilityState={{ selected: chosen === mode }}
                  onPress={() => {
                    if (mode === 'short') {
                      setWantsShort(true);
                      return;
                    }
                    setWantsShort(false);
                    if (settings.count_mode !== 'full') void change({ count_mode: 'full' });
                  }}
                  style={[styles.modeRow, chosen === mode && styles.chipOn]}
                >
                  <Body style={styles.bold}>{label}</Body>
                  <Small style={styles.muted}>{sub}</Small>
                </Pressable>
              ))}
            </View>

            {chosen === 'short' ? (
              <View style={styles.box}>
                {settings.count_mode !== 'short' ? (
                  <Small style={styles.muted}>{s.pickToSwitch}</Small>
                ) : null}
                <Body style={styles.bold}>{s.weeklyDay}</Body>
                <Small style={styles.muted}>{s.weeklyDayHelp}</Small>
                {chips(
                  [0, 1, 2, 3, 4, 5, 6] as const,
                  settings.weekly_count_day,
                  (d) => s.days[d],
                  (d) => void change({ weekly_count_day: d }),
                )}
              </View>
            ) : null}

            {[
              ...(chosen === 'short'
                ? [
                    {
                      label: s.dailyItems,
                      sub: daily === null ? '' : s.dailyItemsSub(daily),
                      href: '/settings/daily-items',
                    },
                  ]
                : []),
              { label: s.areas, sub: s.areasSub, href: '/settings/storage-areas' },
            ].map((row) => (
              <Pressable
                key={row.href}
                accessibilityRole="button"
                onPress={() => router.push(row.href as never)}
                style={styles.row}
              >
                <View style={styles.rowMain}>
                  <Body style={styles.bold}>{row.label}</Body>
                  {row.sub ? <Small style={styles.muted}>{row.sub}</Small> : null}
                </View>
                <Icon name="chevronRight" size={20} colour={colours.muted} />
              </Pressable>
            ))}

            <View style={styles.box}>
              <Toggle
                title={s.spotOn}
                helpText={s.spotHelp}
                value={settings.spot_checks_enabled}
                onChange={(on) => void change({ spot_checks_enabled: on })}
              />
              {settings.spot_checks_enabled ? (
                <>
                  <Body style={styles.bold}>{s.spotItems}</Body>
                  {chips(
                    [3, 4, 5] as const,
                    settings.spot_check_items,
                    String,
                    (n) => void change({ spot_check_items: n }),
                  )}
                  <Body style={styles.bold}>{s.spotPerDay}</Body>
                  {chips(
                    [1, 2, 3] as const,
                    settings.spot_checks_per_day,
                    String,
                    (n) => void change({ spot_checks_per_day: n }),
                  )}
                </>
              ) : null}
            </View>
          </>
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
  muted: { color: colours.muted },
  bold: { fontFamily: fonts.bodyExtraBold },
  box: {
    gap: spacing.sm,
    padding: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.lg,
    backgroundColor: colours.card,
  },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  modeRow: {
    minHeight: MIN_TOUCH_TARGET,
    gap: 2,
    padding: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.lg,
  },
  chip: {
    minWidth: MIN_TOUCH_TARGET,
    minHeight: MIN_TOUCH_TARGET,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.pill,
  },
  chipOn: { borderColor: colours.primary, backgroundColor: colours.mint },
  chipText: { fontFamily: fonts.bodyExtraBold },
  row: {
    minHeight: MIN_TOUCH_TARGET + 12,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
    padding: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.lg,
    backgroundColor: colours.card,
  },
  rowMain: { flex: 1, minWidth: 0 },
});
