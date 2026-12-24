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
  TextField,
} from '../../src/ui';
import { HOME_CONTENT_WIDTH } from '../../src/ui/constants';

const s = strings.countingSetup;

type Area = { id: number; name: string; order: number };
type Suggestion = { suggested_ids: number[]; saved_by_owner: boolean };

/** Settings › Counting › Pick daily items. Every item has a tick: ticked items are counted every day,
 * the rest weekly. The first time the owner opens it EK pre-ticks its suggestion; nothing is saved
 * until the owner taps Save. "Let EK suggest again" only re-ticks. */
export default function DailyItems() {
  const router = useRouter();
  const { status, user, businesses, authedFetch } = useAuth();
  const business = businesses[0];
  const [items, setItems] = useState<StockItem[] | null>(null);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [areas, setAreas] = useState<Area[]>([]);
  const [suggested, setSuggested] = useState<number[]>([]);
  const [fromEk, setFromEk] = useState(false);
  const [query, setQuery] = useState('');
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [note, setNote] = useState<string | null>(null);

  const load = useCallback(() => {
    if (!business) return;
    setFailed(false);
    const base = `/businesses/${business.id}`;
    Promise.all([
      authedFetch<StockItem[]>(`${base}/stock-items/`),
      authedFetch<Suggestion>(`${base}/stock-items/count-frequency/`),
      authedFetch<{ areas: Area[] }>(`${base}/storage-areas/`),
    ])
      .then(([list, suggestion, shelf]) => {
        setItems(list);
        setAreas(shelf.areas);
        setSuggested(suggestion.suggested_ids);
        // First time here: EK's suggestion is pre-ticked. Once the owner has saved a list, show theirs.
        setFromEk(!suggestion.saved_by_owner);
        setPicked(
          new Set(
            suggestion.saved_by_owner
              ? list.filter((i) => i.count_frequency === 'daily').map((i) => i.id)
              : suggestion.suggested_ids,
          ),
        );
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
      setFromEk(false);
    } catch {
      setNote(s.failed);
    } finally {
      setBusy(false);
    }
  }

  const needle = query.trim().toLowerCase();
  const shown = (items ?? []).filter((i) => !needle || i.name.toLowerCase().includes(needle));
  const shelves = [...areas]
    .sort((x, y) => x.order - y.order)
    .map((area) => ({
      key: String(area.id),
      name: area.name,
      rows: shown.filter((i) => i.storage_area === area.id),
    }))
    .concat([
      {
        key: 'none',
        name: s.noShelf,
        rows: shown.filter((i) => !areas.some((a) => a.id === i.storage_area)),
      },
    ])
    .filter((group) => group.rows.length > 0);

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
          <Small style={styles.count}>
            {s.dailyCount(picked.size, Math.max(0, (items?.length ?? 0) - picked.size))}
          </Small>
          <Button
            label={s.letEkPick}
            variant="secondary"
            compact
            onPress={() => {
              setPicked(new Set(suggested));
              setFromEk(true);
              setNote(s.suggestedAgain);
            }}
          />
        </View>
        {fromEk && !note ? <Small style={styles.muted}>{s.suggestionNote}</Small> : null}
        <TextField label={s.dailySearch} value={query} onChangeText={setQuery} />
        {note ? <Banner kind={note === s.saved ? 'success' : 'error'}>{note}</Banner> : null}
        {failed ? (
          <ReadError onRetry={load} loading={false} />
        ) : !items ? (
          <ActivityIndicator color={colours.primary} />
        ) : (
          shelves.map((group) => (
            <View key={group.key} style={styles.group}>
              <Small style={styles.count}>{group.name}</Small>
              {group.rows.map((item) => (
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
                />
              ))}
            </View>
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
  group: { gap: spacing.xs },
});
