import { Redirect, useRouter } from 'expo-router';
import React, { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, StyleSheet, View } from 'react-native';

import { ApiError } from '../src/api/client';
import type { SpotCheck, SpotCheckResponse } from '../src/api/counts';
import { useAuth } from '../src/auth/AuthContext';
import { can } from '../src/auth/permissions';
import { defaultEntryUnit, QuantityInput } from '../src/forms/QuantityInput';
import { strings } from '../src/strings';
import { colours, fonts, radii, spacing } from '../src/theme/tokens';
import {
  AppShell,
  Banner,
  Body,
  Button,
  Heading,
  Icon,
  NoAccess,
  ReadError,
  Screen,
  Small,
} from '../src/ui';
import { HOME_CONTENT_WIDTH } from '../src/ui/constants';

const s = strings.spot;

type Entry = { qty: string; unit: string | null };

/** C4 "Spot check": count a handful of items blind. Each row is the item, its shelf, an empty number
 * and the unit; nothing about what it should be. */
export default function SpotCheckScreen() {
  const router = useRouter();
  const { status, user, businesses, authedFetch } = useAuth();
  const business = businesses[0];
  const [check, setCheck] = useState<SpotCheck | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [entries, setEntries] = useState<Record<number, Entry>>({});
  const [saving, setSaving] = useState(false);
  const [saved, setSaved] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    if (!business) return;
    setLoading(true);
    setFailed(false);
    authedFetch<SpotCheckResponse>(`/businesses/${business.id}/counts/spot/`)
      .then((response) => {
        setCheck(response.check);
        const start: Record<number, Entry> = {};
        for (const item of response.check?.items ?? []) {
          start[item.id] = { qty: '', unit: defaultEntryUnit(item) };
        }
        setEntries(start);
      })
      .catch(() => setFailed(true))
      .finally(() => setLoading(false));
  }, [business, authedFetch]);

  useEffect(load, [load]);

  if (status === 'bootstrapping') {
    return (
      <View style={styles.loading}>
        <ActivityIndicator color={colours.primary} />
      </View>
    );
  }
  if (status === 'signedOut' || !user) return <Redirect href="/login" />;
  if (!business) return <Redirect href="/home" />;
  if (!can(business.permissions ?? [], 'counts.create')) {
    return (
      <AppShell active="stock">
        <Screen maxWidth={HOME_CONTENT_WIDTH}>
          <NoAccess />
        </Screen>
      </AppShell>
    );
  }

  const ready = !!check && check.items.every((item) => (entries[item.id]?.qty ?? '').trim() !== '');

  async function save() {
    if (!business || !check) return;
    if (!ready) {
      setError(s.needAll);
      return;
    }
    setSaving(true);
    setError(null);
    try {
      await authedFetch(`/businesses/${business.id}/counts/spot/`, {
        method: 'POST',
        body: {
          check_id: check.id,
          lines: check.items.map((item) => ({
            stock_item: item.id,
            counted_qty: entries[item.id].qty.trim().replace(',', '.'),
            entry_unit: entries[item.id].unit,
          })),
        },
      });
      setSaved(true);
    } catch (err) {
      setError(err instanceof ApiError && err.message.includes('expired') ? s.expired : s.failed);
    } finally {
      setSaving(false);
    }
  }

  if (saved) {
    return (
      <AppShell active="home">
        <Screen maxWidth={HOME_CONTENT_WIDTH}>
          <View style={styles.centre}>
            <View style={styles.tick}>
              <Icon name="success" size={32} colour={colours.card} />
            </View>
            <Heading level={1}>{s.savedTitle}</Heading>
            <Body style={styles.muted}>{s.savedBody}</Body>
            <Button label={s.back} onPress={() => router.replace('/home')} />
          </View>
        </Screen>
      </AppShell>
    );
  }

  return (
    <AppShell active="home">
      <Screen
        maxWidth={HOME_CONTENT_WIDTH}
        bottomBar={
          check ? (
            <Button
              label={saving ? s.saving : s.save}
              onPress={() => void save()}
              loading={saving}
              disabled={!ready}
            />
          ) : undefined
        }
      >
        <Heading level={1}>{s.title}</Heading>
        {failed ? (
          <ReadError onRetry={load} loading={loading} />
        ) : loading ? (
          <ActivityIndicator color={colours.primary} />
        ) : !check ? (
          <>
            <Body style={styles.muted}>{s.noneDue}</Body>
            <Button label={s.back} variant="secondary" onPress={() => router.replace('/home')} />
          </>
        ) : (
          <>
            <Body style={styles.muted}>{s.help}</Body>
            {error ? <Banner kind="error">{error}</Banner> : null}
            {check.items.map((item) => (
              <View key={item.id} style={styles.card}>
                <View style={styles.head}>
                  <Body style={styles.name}>{item.name}</Body>
                  {item.area ? <Small style={styles.area}>{item.area}</Small> : null}
                </View>
                <QuantityInput
                  label={s.howMany}
                  quantity={entries[item.id]?.qty ?? ''}
                  onQuantityChange={(qty) =>
                    setEntries((current) => ({
                      ...current,
                      [item.id]: { ...(current[item.id] ?? { unit: null }), qty },
                    }))
                  }
                  entryUnit={entries[item.id]?.unit ?? null}
                  onEntryUnitChange={(unit) =>
                    setEntries((current) => ({
                      ...current,
                      [item.id]: { ...(current[item.id] ?? { qty: '' }), unit },
                    }))
                  }
                  stockItem={item}
                  showUnitInLabel
                />
              </View>
            ))}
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
  centre: { alignItems: 'center', gap: spacing.md, paddingVertical: spacing.xl },
  tick: {
    width: 64,
    height: 64,
    borderRadius: 32,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colours.primary,
  },
  card: {
    gap: spacing.sm,
    padding: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.lg,
    backgroundColor: colours.card,
  },
  head: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  name: { flex: 1, fontFamily: fonts.bodyExtraBold },
  area: {
    color: colours.primary,
    fontFamily: fonts.bodyExtraBold,
    paddingHorizontal: spacing.sm,
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
  },
});
