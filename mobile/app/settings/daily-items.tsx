import { Redirect, useRouter } from 'expo-router';
import React, { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, StyleSheet, View } from 'react-native';

import type { StockItem } from '../../src/api/stock';
import { useAuth } from '../../src/auth/AuthContext';
import { can } from '../../src/auth/permissions';
import { strings } from '../../src/strings';
import { colours, fonts, spacing } from '../../src/theme/tokens';
import {
  AppShell,
  Banner,
  Body,
  Button,
  Checkbox,
  Heading,
  NoAccess,
  ReadError,
  Screen,
  Small,
} from '../../src/ui';
import { HOME_CONTENT_WIDTH } from '../../src/ui/constants';

const s = strings.countingSetup;

/** Settings › Counting › Daily count items: tick what is counted every day; the rest is weekly. */
export default function DailyItems() {
  const router = useRouter();
  const { status, user, businesses, authedFetch } = useAuth();
  const business = businesses[0];
  const [items, setItems] = useState<StockItem[] | null>(null);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  const load = useCallback(() => {
    if (!business) return;
    setFailed(false);
    authedFetch<StockItem[]>(`/businesses/${business.id}/stock-items/`)
      .then((list) => {
        setItems(list.filter((i) => !i.is_consumable));
        setPicked(new Set(list.filter((i) => i.count_frequency === 'daily').map((i) => i.id)));
      })
      .catch(() => setFailed(true));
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
  if (!can(business.permissions ?? [], 'stockitems.manage')) {
    return (
      <AppShell active="settings">
        <Screen maxWidth={HOME_CONTENT_WIDTH}>
          <NoAccess />
        </Screen>
      </AppShell>
    );
  }

  async function post(body: Record<string, unknown>) {
    setBusy(true);
    setNote(null);
    try {
      await authedFetch(`/businesses/${business!.id}/stock-items/count-frequency/`, {
        method: 'POST',
        body,
      });
      setNote(strings.countingSetup.saved);
      load();
    } catch {
      setNote(s.failed);
    } finally {
      setBusy(false);
    }
  }

  return (
    <AppShell active="settings">
      <Screen
        maxWidth={HOME_CONTENT_WIDTH}
        bottomBar={
          <Button
            label={s.saveDaily}
            onPress={() => void post({ daily_ids: [...picked] })}
            loading={busy}
          />
        }
      >
        <Heading level={1}>{s.dailyTitle}</Heading>
        <Body style={styles.muted}>{s.dailyHelp}</Body>
        <View style={styles.top}>
          <Small style={styles.count}>{s.dailyCount(picked.size)}</Small>
          <Button
            label={s.letEkPick}
            variant="secondary"
            compact
            onPress={() => void post({ auto: true })}
          />
        </View>
        {note ? <Banner kind={note === s.saved ? 'success' : 'error'}>{note}</Banner> : null}
        {failed ? (
          <ReadError onRetry={load} loading={false} />
        ) : !items ? (
          <ActivityIndicator color={colours.primary} />
        ) : (
          items.map((item) => (
            <Checkbox
              key={item.id}
              checked={picked.has(item.id)}
              onChange={(on) =>
                setPicked((current) => {
                  const next = new Set(current);
                  if (on) next.add(item.id);
                  else next.delete(item.id);
                  return next;
                })
              }
              title={item.name}
              helpText={item.group || undefined}
            />
          ))
        )}
        <Button label={strings.recipes.card.back} variant="link" onPress={() => router.back()} />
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
  top: { gap: spacing.sm },
  count: { fontFamily: fonts.bodyExtraBold },
});
