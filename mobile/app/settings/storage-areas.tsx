import { Redirect } from 'expo-router';
import React, { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';

import type { StockItem } from '../../src/api/stock';
import { useAuth } from '../../src/auth/AuthContext';
import { can } from '../../src/auth/permissions';
import { strings } from '../../src/strings';
import { colours, fonts, radii, spacing } from '../../src/theme/tokens';
import {
  AppShell,
  Banner,
  Body,
  Button,
  Checkbox,
  ConfirmDialog,
  Heading,
  NoAccess,
  ReadError,
  Screen,
  Sheet,
  Small,
  TextField,
} from '../../src/ui';
import { HOME_CONTENT_WIDTH, MIN_TOUCH_TARGET } from '../../src/ui/constants';

const s = strings.countingSetup;

type Area = { id: number; name: string; order: number; items: number };

/** Settings › Counting › Storage areas: the shelves a count walks, in order. Rename, add, delete,
 * reorder, and move items between shelves. */
export default function StorageAreas() {
  const { status, user, businesses, authedFetch } = useAuth();
  const business = businesses[0];
  const [areas, setAreas] = useState<Area[] | null>(null);
  const [items, setItems] = useState<StockItem[]>([]);
  const [failed, setFailed] = useState(false);
  const [picked, setPicked] = useState<Set<number>>(new Set());
  const [naming, setNaming] = useState<{ id: number | null; name: string } | null>(null);
  const [deleting, setDeleting] = useState<Area | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    if (!business) return;
    setFailed(false);
    Promise.all([
      authedFetch<{ areas: Area[] }>(`/businesses/${business.id}/storage-areas/`),
      authedFetch<StockItem[]>(`/businesses/${business.id}/stock-items/`),
    ])
      .then(([list, stock]) => {
        setAreas(list.areas);
        setItems(stock.filter((i) => !i.is_consumable));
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

  async function call(
    path: string,
    method: 'GET' | 'POST' | 'PATCH' | 'PUT' | 'DELETE',
    body?: unknown,
  ) {
    setError(null);
    try {
      const result = await authedFetch<{ areas: Area[] }>(`/businesses/${business!.id}/${path}`, {
        method,
        body,
      });
      if (result?.areas) setAreas(result.areas);
      return true;
    } catch (err) {
      setError(err instanceof Error && err.message ? err.message : s.failed);
      return false;
    }
  }

  async function move(index: number, direction: -1 | 1) {
    if (!areas) return;
    const next = [...areas];
    const target = index + direction;
    if (target < 0 || target >= next.length) return;
    [next[index], next[target]] = [next[target], next[index]];
    setAreas(next);
    await call('storage-areas/order/', 'POST', { ids: next.map((a) => a.id) });
  }

  async function saveName() {
    if (!naming) return;
    const ok = naming.id
      ? await call(`storage-areas/${naming.id}/`, 'PATCH', { name: naming.name })
      : await call('storage-areas/', 'POST', { name: naming.name });
    if (ok) setNaming(null);
  }

  async function moveItems(areaId: number) {
    const ok = await call('stock-items/storage-area/', 'POST', { ids: [...picked], area: areaId });
    if (ok) {
      setPicked(new Set());
      load();
    }
  }

  return (
    <AppShell active="settings">
      <Screen maxWidth={HOME_CONTENT_WIDTH}>
        <Heading level={1}>{s.areasTitle}</Heading>
        <Body style={styles.muted}>{s.areasHelp}</Body>
        {error ? <Banner kind="error">{error}</Banner> : null}
        {failed ? (
          <ReadError onRetry={load} loading={false} />
        ) : !areas ? (
          <ActivityIndicator color={colours.primary} />
        ) : (
          <>
            {picked.size > 0 ? (
              <View style={styles.moveBar}>
                <Small style={styles.bold}>{s.moveTo(picked.size)}</Small>
                <View style={styles.chips}>
                  {areas.map((area) => (
                    <Pressable
                      key={area.id}
                      accessibilityRole="button"
                      onPress={() => void moveItems(area.id)}
                      style={styles.chip}
                    >
                      <Small style={styles.bold}>{area.name}</Small>
                    </Pressable>
                  ))}
                </View>
              </View>
            ) : null}
            {areas.map((area, index) => (
              <View key={area.id} style={styles.box}>
                <View style={styles.head}>
                  <View style={styles.headMain}>
                    <Body style={styles.bold}>{area.name}</Body>
                    <Small style={styles.muted}>{s.itemsCount(area.items)}</Small>
                  </View>
                  <Pressable
                    accessibilityRole="button"
                    accessibilityLabel={`${s.moveUp} ${area.name}`}
                    onPress={() => void move(index, -1)}
                    style={styles.small}
                  >
                    <Small style={styles.link}>▲</Small>
                  </Pressable>
                  <Pressable
                    accessibilityRole="button"
                    accessibilityLabel={`${s.moveDown} ${area.name}`}
                    onPress={() => void move(index, 1)}
                    style={styles.small}
                  >
                    <Small style={styles.link}>▼</Small>
                  </Pressable>
                  <Pressable
                    accessibilityRole="button"
                    onPress={() => setNaming({ id: area.id, name: area.name })}
                    style={styles.small}
                  >
                    <Small style={styles.link}>{s.rename}</Small>
                  </Pressable>
                  {area.name.toLowerCase() !== 'other' ? (
                    <Pressable
                      accessibilityRole="button"
                      onPress={() => setDeleting(area)}
                      style={styles.small}
                    >
                      <Small style={styles.danger}>{s.deleteArea}</Small>
                    </Pressable>
                  ) : null}
                </View>
                {items
                  .filter((i) => i.storage_area === area.id)
                  .map((item) => (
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
            ))}
            <Button
              label={s.addArea}
              variant="secondary"
              onPress={() => setNaming({ id: null, name: '' })}
            />
          </>
        )}
      </Screen>

      <Sheet
        visible={naming !== null}
        onClose={() => setNaming(null)}
        title={naming?.id ? s.rename : s.addArea}
      >
        <View style={styles.sheet}>
          <TextField
            label={s.areaName}
            value={naming?.name ?? ''}
            onChangeText={(name) =>
              setNaming((current) => (current ? { ...current, name } : current))
            }
          />
          {error ? <Banner kind="error">{error}</Banner> : null}
          <Button
            label={strings.recipes.card.saveDone}
            onPress={() => void saveName()}
            disabled={!naming?.name.trim()}
          />
        </View>
      </Sheet>
      <ConfirmDialog
        visible={deleting !== null}
        title={`${s.deleteArea} ${deleting?.name ?? ''}?`}
        body={s.deleteAreaBody}
        confirmLabel={s.deleteArea}
        cancelLabel={strings.recipes.card.back}
        onConfirm={() => {
          const area = deleting;
          setDeleting(null);
          if (area) void call(`storage-areas/${area.id}/`, 'DELETE').then(load);
        }}
        onCancel={() => setDeleting(null)}
      />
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
  head: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: spacing.sm },
  headMain: { flex: 1, minWidth: 120 },
  small: {
    minHeight: MIN_TOUCH_TARGET,
    minWidth: 36,
    justifyContent: 'center',
    alignItems: 'center',
  },
  link: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  danger: { color: colours.danger, fontFamily: fonts.bodyExtraBold },
  moveBar: {
    gap: spacing.sm,
    padding: spacing.md,
    borderRadius: radii.md,
    backgroundColor: colours.mint,
  },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  chip: {
    minHeight: MIN_TOUCH_TARGET,
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
    borderWidth: 2,
    borderColor: colours.primary,
    borderRadius: radii.pill,
    backgroundColor: colours.card,
  },
  sheet: { gap: spacing.md, marginBottom: spacing.lg },
});
