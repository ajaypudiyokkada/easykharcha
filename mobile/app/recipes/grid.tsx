import { Redirect, useNavigation, useRouter } from 'expo-router';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Platform,
  Pressable,
  ScrollView,
  StyleSheet,
  TextInput,
  useWindowDimensions,
  View,
} from 'react-native';

import type { SizeGroups } from '../../src/api/recipes';
import type { SellItem, StockItem } from '../../src/api/stock';
import { useAuth } from '../../src/auth/AuthContext';
import { can } from '../../src/auth/permissions';
import { guessUnit } from '../../src/forms/unitGuess';
import { formatRupees } from '../../src/format';
import { gridColumnIds, type GridDish } from '../../src/recipes/gridColumns';
import { strings } from '../../src/strings';
import { colours, fonts, radii, spacing } from '../../src/theme/tokens';
import {
  AppShell,
  Banner,
  Body,
  Button,
  ConfirmDialog,
  Heading,
  NoAccess,
  ReadError,
  Screen,
  Sheet,
  Small,
  TextField,
} from '../../src/ui';
import { MIN_TOUCH_TARGET } from '../../src/ui/constants';

const s = strings.recipes.grid;
const MIN_GRID_WIDTH = 1024;
const ROW_H = 56;
const HEAD_H = 36;
const COL_W = 112;
const NAME_W = 220;
const COST_W = 128;

type Cells = Record<number, Record<number, string>>;
type AutoInfo = { baseId: number; ratio: number; manual: boolean };
type Row = { kind: 'head'; label: string } | { kind: 'dish'; dish: SellItem; index: number };

const parse = (text: string | undefined): number | null => {
  if (text === undefined || text.trim() === '') return null;
  const n = Number(text.trim().replace(',', '.'));
  return Number.isFinite(n) && n >= 0 ? n : NaN;
};

/** R5 "Recipe grid": every dish a row, every main stock item a column, an amount per plate in each
 * cell. Laptop only. Save sends the changed dishes in one call. */
export default function RecipeGrid() {
  const router = useRouter();
  const navigation = useNavigation();
  const { width } = useWindowDimensions();
  const { status, user, businesses, authedFetch } = useAuth();
  const business = businesses[0];

  const [dishes, setDishes] = useState<SellItem[] | null>(null);
  const [stock, setStock] = useState<StockItem[]>([]);
  const [groups, setGroups] = useState<SizeGroups | null>(null);
  const [failed, setFailed] = useState(false);
  const [cells, setCells] = useState<Cells>({});
  const [orig, setOrig] = useState<Cells>({});
  const [manualLocal, setManualLocal] = useState<Set<number>>(new Set());
  const [filter, setFilter] = useState<'all' | 'needed' | string>('all');
  const [search, setSearch] = useState('');
  const [extraCols, setExtraCols] = useState<number[]>([]);
  const [picking, setPicking] = useState(false);
  const [pickSearch, setPickSearch] = useState('');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [leave, setLeave] = useState<{ action?: unknown; to?: string } | null>(null);
  const refs = useRef(new Map<string, TextInput>());
  const caret = useRef({ start: 0, end: 0 });

  const stockById = useMemo(() => new Map(stock.map((item) => [item.id, item])), [stock]);

  const load = useCallback(() => {
    if (!business) return;
    setFailed(false);
    Promise.all([
      authedFetch<SellItem[]>(`/businesses/${business.id}/sell-items/`),
      authedFetch<StockItem[]>(`/businesses/${business.id}/stock-items/`),
      authedFetch<SizeGroups>(`/businesses/${business.id}/sell-items/size-groups/`),
    ])
      .then(([sellItems, stockItems, sizeGroups]) => {
        const made = sellItems.filter((d) => d.active && d.item_kind !== 'bought');
        const byId = new Map(stockItems.map((i) => [i.id, i]));
        const start: Cells = {};
        for (const dish of made) {
          start[dish.id] = {};
          for (const line of dish.ingredients) {
            if (byId.get(line.stock_item)?.is_consumable) continue;
            start[dish.id][line.stock_item] = String(Number(line.quantity));
          }
        }
        setStock(stockItems);
        setGroups(sizeGroups);
        setDishes(made);
        setCells(start);
        setOrig(JSON.parse(JSON.stringify(start)));
        setManualLocal(new Set());
      })
      .catch(() => setFailed(true));
  }, [business, authedFetch]);

  useEffect(load, [load]);

  // Sizes of one dish: an automatic size shows what its base size gives, greyed.
  const auto = useMemo(() => {
    const map = new Map<number, AutoInfo>();
    for (const group of groups?.groups ?? []) {
      const base = group.members.find((m) => m.is_base);
      if (!base) continue;
      for (const member of group.members) {
        if (member.is_base) continue;
        map.set(member.sell_item, {
          baseId: base.sell_item,
          ratio: Number(member.factor) / Number(base.factor),
          manual: member.is_manual,
        });
      }
    }
    return map;
  }, [groups]);
  const isAuto = (dishId: number) => {
    const info = auto.get(dishId);
    return !!info && !info.manual && !manualLocal.has(dishId);
  };

  const amountOf = useCallback(
    (dishId: number, stockId: number): string => {
      const info = auto.get(dishId);
      if (info && !info.manual && !manualLocal.has(dishId)) {
        const base = parse(cells[info.baseId]?.[stockId]);
        return base && base > 0 ? String(Math.round(base * info.ratio * 1000) / 1000) : '';
      }
      return cells[dishId]?.[stockId] ?? '';
    },
    [auto, cells, manualLocal],
  );

  const categories = useMemo(
    () => [...new Set((dishes ?? []).map((d) => d.group || 'Other'))].sort(),
    [dishes],
  );
  const needed = useCallback(
    (dish: SellItem) => !Object.values(orig[dish.id] ?? {}).some((v) => (parse(v) ?? 0) > 0),
    [orig],
  );

  const visible = useMemo(() => {
    const key = search.trim().toLowerCase();
    return (dishes ?? [])
      .filter((d) =>
        filter === 'needed' ? needed(d) : filter === 'all' ? true : (d.group || 'Other') === filter,
      )
      .filter((d) => !key || d.name.toLowerCase().includes(key))
      .sort(
        (a, b) =>
          (a.group || 'Other').localeCompare(b.group || 'Other') || a.name.localeCompare(b.name),
      );
  }, [dishes, filter, search, needed]);

  const rows: Row[] = useMemo(() => {
    const out: Row[] = [];
    let last = '';
    let index = 0;
    for (const dish of visible) {
      const label = dish.group || 'Other';
      if (label !== last) {
        out.push({ kind: 'head', label });
        last = label;
      }
      out.push({ kind: 'dish', dish, index });
      index += 1;
    }
    return out;
  }, [visible]);

  // Every non-consumable item a dish uses (an automatic size uses what its base gives).
  const usedItems = useCallback(
    (dishId: number): number[] => {
      const info = auto.get(dishId);
      const ids = new Set(Object.keys(cells[dishId] ?? {}).map(Number));
      if (info && isAuto(dishId))
        Object.keys(cells[info.baseId] ?? {}).forEach((k) => ids.add(Number(k)));
      return [...ids].filter(
        (id) => !stockById.get(id)?.is_consumable && (parse(amountOf(dishId, id)) ?? 0) > 0,
      );
    },
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [cells, auto, amountOf, stockById, manualLocal],
  );

  // Columns: only items that are a main item (top 3 by cost) in at least one visible dish, at most 12,
  // most used first, plus any added by hand. The other lines stay on the recipe, just not as columns.
  const columns = useMemo(() => {
    const gridDishes: GridDish[] = visible.map((dish) => ({
      id: dish.id,
      lines: usedItems(dish.id).map((id) => {
        const item = stockById.get(id)!;
        const amount = parse(amountOf(dish.id, id)) ?? 0;
        const price = Number(item.last_unit_price ?? item.usual_price);
        return {
          stockId: id,
          name: item.name,
          consumable: false,
          cost: item.last_unit_price === null && item.usual_price === null ? null : amount * price,
        };
      }),
    }));
    return gridColumnIds(gridDishes, extraCols)
      .map((id) => stockById.get(id))
      .filter((item): item is StockItem => !!item && !item.is_consumable);
  }, [visible, usedItems, amountOf, stockById, extraCols]);

  const isDirty = (dishId: number, stockId: number) =>
    (cells[dishId]?.[stockId] ?? '') !== (orig[dishId]?.[stockId] ?? '') && !isAuto(dishId);
  const dirtyDishes = useMemo(() => {
    const ids: number[] = [];
    for (const dish of dishes ?? []) {
      const a = cells[dish.id] ?? {};
      const b = orig[dish.id] ?? {};
      const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
      const changed = [...keys].some((k) => (a[Number(k)] ?? '') !== (b[Number(k)] ?? ''));
      if (changed || (manualLocal.has(dish.id) && changed)) ids.push(dish.id);
    }
    return ids;
  }, [dishes, cells, orig, manualLocal]);
  const dirtyCount = dirtyDishes.length;

  // Leaving with unsaved changes asks first.
  useEffect(() => {
    if (Platform.OS === 'web' && typeof window !== 'undefined') {
      const handler = (event: BeforeUnloadEvent) => {
        if (dirtyCount > 0) event.preventDefault();
      };
      window.addEventListener('beforeunload', handler);
      return () => window.removeEventListener('beforeunload', handler);
    }
    return undefined;
  }, [dirtyCount]);
  useEffect(() => {
    return navigation.addListener(
      'beforeRemove',
      (event: { preventDefault: () => void; data: { action: unknown } }) => {
        if (dirtyCount === 0) return;
        event.preventDefault();
        setLeave({ action: event.data.action });
      },
    );
  }, [navigation, dirtyCount]);

  function setCell(dishId: number, stockId: number, text: string) {
    const info = auto.get(dishId);
    setCells((current) => {
      const next = { ...current, [dishId]: { ...(current[dishId] ?? {}) } };
      if (info && !info.manual && !manualLocal.has(dishId)) {
        // Typing into an automatic size makes it manual: it keeps the amounts it showed.
        for (const id of usedItems(dishId)) {
          const shown = amountOf(dishId, id);
          if (shown) next[dishId][id] = shown;
        }
      }
      if (text.trim() === '') delete next[dishId][stockId];
      else next[dishId][stockId] = text;
      return next;
    });
    if (info && !info.manual && !manualLocal.has(dishId)) {
      setManualLocal((current) => new Set(current).add(dishId));
    }
  }

  function focusCell(row: number, col: number) {
    const input = refs.current.get(`${row}:${col}`);
    if (input) input.focus();
  }

  function costOf(dishId: number): { total: number; unknown: boolean; pct: number } {
    let total = 0;
    let unknown = false;
    for (const id of usedItems(dishId)) {
      const item = stockById.get(id)!;
      const amount = parse(amountOf(dishId, id)) ?? 0;
      const price = Number(item.last_unit_price ?? item.usual_price);
      if (item.last_unit_price === null && item.usual_price === null) unknown = true;
      else if (Number.isFinite(price)) total += amount * price;
    }
    const selling = Number(dishes?.find((d) => d.id === dishId)?.selling_price);
    return { total, unknown, pct: selling > 0 ? Math.round((total / selling) * 100) : 0 };
  }

  async function save() {
    if (!business) return;
    setError(null);
    const recipes = [];
    for (const dishId of dirtyDishes) {
      const lines = [];
      for (const col of columns.concat(
        stock.filter((i) => cells[dishId]?.[i.id] !== undefined && !columns.includes(i)),
      )) {
        const text = amountOf(dishId, col.id);
        const amount = parse(text);
        if (Number.isNaN(amount)) {
          setError(s.badAmount);
          return;
        }
        if (amount && amount > 0) lines.push({ stock_item: col.id, quantity: String(amount) });
      }
      recipes.push({ sell_item: dishId, lines });
    }
    setSaving(true);
    try {
      const result = await authedFetch<{ saved: number }>(
        `/businesses/${business.id}/sell-items/recipes/bulk/`,
        {
          method: 'POST',
          body: { recipes },
        },
      );
      setToast(s.saved(result.saved));
      load();
    } catch {
      setError(strings.recipes.card.saveFailed);
    } finally {
      setSaving(false);
    }
  }

  async function addColumn(item: StockItem) {
    setExtraCols((c) => (c.includes(item.id) ? c : [...c, item.id]));
    setPicking(false);
    setPickSearch('');
  }

  async function createColumn(name: string) {
    if (!business) return;
    try {
      const [created] = await authedFetch<StockItem[]>(
        `/businesses/${business.id}/stock-items/bulk/`,
        {
          method: 'POST',
          body: { items: [{ name: name.trim(), unit: guessUnit(name, '') ?? 'g' }] },
        },
      );
      setStock((current) => [...current, created]);
      void addColumn(created);
    } catch {
      setError(strings.recipes.card.saveFailed);
    }
  }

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
        <Screen>
          <NoAccess />
        </Screen>
      </AppShell>
    );
  }
  if (width < MIN_GRID_WIDTH) {
    return (
      <AppShell active="settings">
        <Screen>
          <Heading level={1}>{s.title}</Heading>
          <Body>{s.laptopOnly}</Body>
          <Button
            label={s.laptopOnlyLink}
            onPress={() => router.replace('/recipes/best-sellers?returnTo=settings')}
          />
        </Screen>
      </AppShell>
    );
  }

  const pickList = stock.filter(
    (i) =>
      i.active !== false &&
      !i.is_consumable &&
      !columns.some((c) => c.id === i.id) &&
      (!pickSearch.trim() || i.name.toLowerCase().includes(pickSearch.trim().toLowerCase())),
  );
  const exactPick = stock.some(
    (i) => i.name.trim().toLowerCase() === pickSearch.trim().toLowerCase(),
  );

  return (
    <AppShell active="settings">
      <Screen
        maxWidth={1400}
        bottomBar={
          <View style={styles.bottom}>
            {error ? <Banner kind="error">{error}</Banner> : null}
            <View style={styles.bottomRow}>
              <Pressable
                accessibilityRole="button"
                onPress={() =>
                  dirtyCount > 0
                    ? setLeave({ to: '/settings/sell' })
                    : router.replace('/settings/sell')
                }
                style={styles.link}
              >
                <Small style={styles.linkText}>{s.back}</Small>
              </Pressable>
              <View style={styles.saveWrap}>
                <Button
                  label={dirtyCount > 0 ? s.saveN(dirtyCount) : s.nothingToSave}
                  onPress={() => void save()}
                  disabled={dirtyCount === 0}
                  loading={saving}
                />
              </View>
            </View>
          </View>
        }
      >
        <Heading level={1}>{s.title}</Heading>
        <Small style={styles.muted}>{s.hint}</Small>
        {toast ? <Banner kind="success">{toast}</Banner> : null}

        <View style={styles.filters}>
          {(['all', 'needed', ...categories] as string[]).map((key) => {
            const on = filter === key;
            const label = key === 'all' ? s.filterAll : key === 'needed' ? s.filterNeeded : key;
            return (
              <Pressable
                key={key}
                accessibilityRole="button"
                accessibilityState={{ selected: on }}
                onPress={() => setFilter(key)}
                style={[styles.chip, on && styles.chipOn]}
              >
                <Small style={[styles.chipText, on && styles.chipTextOn]}>{label}</Small>
              </Pressable>
            );
          })}
          <View style={styles.searchBox}>
            <TextField
              label={s.search}
              value={search}
              onChangeText={setSearch}
              clearable
              placeholder={s.search}
            />
          </View>
          <Pressable
            accessibilityRole="button"
            onPress={() => setPicking(true)}
            style={styles.chip}
          >
            <Small style={styles.linkText}>{s.addColumn}</Small>
          </Pressable>
        </View>

        {failed ? (
          <ReadError onRetry={load} loading={false} />
        ) : dishes === null ? (
          <ActivityIndicator color={colours.primary} />
        ) : rows.length === 0 ? (
          <Body style={styles.muted}>{s.empty}</Body>
        ) : (
          <View style={styles.grid}>
            {/* Dish names and prices */}
            <View style={{ width: NAME_W }}>
              <View style={[styles.headCell, { height: 64 }]} />
              {rows.map((row, i) =>
                row.kind === 'head' ? (
                  <View key={`h${i}`} style={[styles.catRow, { height: HEAD_H }]}>
                    <Small style={styles.catText}>{row.label}</Small>
                  </View>
                ) : (
                  <View key={row.dish.id} style={[styles.nameCell, { height: ROW_H }]}>
                    <Body style={styles.dishName} numberOfLines={1}>
                      {row.dish.name}
                    </Body>
                    <Small style={styles.muted}>{formatRupees(row.dish.selling_price)}</Small>
                  </View>
                ),
              )}
            </View>

            {/* Item columns */}
            <ScrollView horizontal style={styles.middle} showsHorizontalScrollIndicator>
              <View>
                <View style={[styles.colHeads, { height: 64 }]}>
                  {columns.map((col) => (
                    <View key={col.id} style={[styles.headCell, { width: COL_W }]}>
                      <Small style={styles.colName} numberOfLines={1}>
                        {col.name}
                      </Small>
                      <Small style={styles.muted}>{col.unit}</Small>
                    </View>
                  ))}
                  {columns.length === 0 ? <Small style={styles.muted}>{s.noColumns}</Small> : null}
                </View>
                {rows.map((row, i) =>
                  row.kind === 'head' ? (
                    <View key={`h${i}`} style={[styles.catRow, { height: HEAD_H }]} />
                  ) : (
                    <View key={row.dish.id} style={[styles.cellRow, { height: ROW_H }]}>
                      {columns.map((col, c) => {
                        const auto_ = isAuto(row.dish.id);
                        const text = amountOf(row.dish.id, col.id);
                        const bad = Number.isNaN(parse(text));
                        return (
                          <View key={col.id} style={{ width: COL_W }}>
                            <TextInput
                              ref={(el) => {
                                const key = `${row.index}:${c}`;
                                if (el) refs.current.set(key, el);
                                else refs.current.delete(key);
                              }}
                              accessibilityLabel={`${row.dish.name}, ${col.name} (${col.unit})`}
                              value={text}
                              onChangeText={(t) => setCell(row.dish.id, col.id, t)}
                              keyboardType="decimal-pad"
                              selectTextOnFocus
                              onSelectionChange={(e) => {
                                caret.current = e.nativeEvent.selection;
                              }}
                              onSubmitEditing={() => focusCell(row.index + 1, c)}
                              onKeyPress={(e) => {
                                const key = e.nativeEvent.key;
                                const atStart =
                                  caret.current.start === 0 && caret.current.end === 0;
                                const atEnd = caret.current.start >= text.length;
                                if (key === 'ArrowDown') focusCell(row.index + 1, c);
                                else if (key === 'ArrowUp') focusCell(row.index - 1, c);
                                else if (key === 'ArrowLeft' && atStart)
                                  focusCell(row.index, c - 1);
                                else if (key === 'ArrowRight' && atEnd) focusCell(row.index, c + 1);
                              }}
                              style={[
                                styles.input,
                                auto_ && styles.inputAuto,
                                isDirty(row.dish.id, col.id) && styles.inputDirty,
                                bad && styles.inputBad,
                              ]}
                            />
                          </View>
                        );
                      })}
                    </View>
                  ),
                )}
              </View>
            </ScrollView>

            {/* Cost per plate */}
            <View style={{ width: COST_W }}>
              <View style={[styles.headCell, { height: 64 }]}>
                <Small style={styles.colName}>{s.cost}</Small>
              </View>
              {rows.map((row, i) => {
                if (row.kind === 'head')
                  return <View key={`h${i}`} style={[styles.catRow, { height: HEAD_H }]} />;
                const cost = costOf(row.dish.id);
                const hasAny = usedItems(row.dish.id).length > 0;
                return (
                  <View key={row.dish.id} style={[styles.costCell, { height: ROW_H }]}>
                    {isAuto(row.dish.id) ? <Small style={styles.autoTag}>{s.auto}</Small> : null}
                    <Small style={styles.costText}>
                      {!hasAny
                        ? ''
                        : cost.unknown
                          ? s.priceNotKnown
                          : s.costValue(formatRupees(cost.total), cost.pct)}
                    </Small>
                  </View>
                );
              })}
            </View>
          </View>
        )}
      </Screen>

      <Sheet visible={picking} onClose={() => setPicking(false)} title={s.addColumnTitle}>
        <View style={styles.pickWrap}>
          <TextField
            label={strings.recipes.card.search}
            value={pickSearch}
            onChangeText={setPickSearch}
            clearable
            placeholder={strings.recipes.card.search}
          />
          {pickSearch.trim() && !exactPick ? (
            <Button
              label={strings.recipes.card.create(pickSearch.trim())}
              variant="secondary"
              onPress={() => void createColumn(pickSearch)}
            />
          ) : null}
          {pickList.slice(0, 40).map((item) => (
            <Pressable
              key={item.id}
              accessibilityRole="button"
              onPress={() => void addColumn(item)}
              style={styles.pickRow}
            >
              <Body>{item.name}</Body>
            </Pressable>
          ))}
        </View>
      </Sheet>

      <ConfirmDialog
        visible={leave !== null}
        title={s.discardTitle}
        body={s.discardBody}
        confirmLabel={s.discard}
        cancelLabel={s.keepEditing}
        onConfirm={() => {
          const target = leave;
          setLeave(null);
          setCells(JSON.parse(JSON.stringify(orig)));
          if (target?.action) navigation.dispatch(target.action as never);
          else router.replace((target?.to ?? '/settings/sell') as never);
        }}
        onCancel={() => setLeave(null)}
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
  filters: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: spacing.sm },
  chip: {
    minHeight: MIN_TOUCH_TARGET,
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.pill,
    backgroundColor: colours.card,
  },
  chipOn: { borderColor: colours.primary, backgroundColor: colours.mint },
  chipText: { fontFamily: fonts.bodyBold },
  chipTextOn: { fontFamily: fonts.bodyExtraBold },
  searchBox: { minWidth: 220 },
  grid: {
    flexDirection: 'row',
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    backgroundColor: colours.card,
    overflow: 'hidden',
  },
  middle: { flex: 1, borderLeftWidth: 1, borderRightWidth: 1, borderColor: colours.mint },
  headCell: {
    justifyContent: 'flex-end',
    paddingHorizontal: spacing.sm,
    paddingBottom: spacing.xs,
    borderBottomWidth: 1,
    borderColor: colours.mint,
  },
  colHeads: { flexDirection: 'row', alignItems: 'flex-end' },
  colName: { fontFamily: fonts.bodyExtraBold },
  catRow: {
    justifyContent: 'center',
    paddingHorizontal: spacing.sm,
    backgroundColor: colours.mint,
  },
  catText: { fontFamily: fonts.bodyExtraBold, color: colours.primary },
  nameCell: {
    justifyContent: 'center',
    paddingHorizontal: spacing.sm,
    borderBottomWidth: 1,
    borderColor: colours.mint,
  },
  dishName: { fontFamily: fonts.bodyExtraBold },
  cellRow: {
    flexDirection: 'row',
    alignItems: 'center',
    borderBottomWidth: 1,
    borderColor: colours.mint,
  },
  input: {
    height: 44,
    marginHorizontal: spacing.xs,
    paddingHorizontal: spacing.sm,
    textAlign: 'right',
    borderWidth: 1,
    borderColor: colours.mint,
    borderRadius: radii.sm,
    color: colours.text,
    fontFamily: fonts.body,
    backgroundColor: colours.card,
  },
  inputAuto: { color: colours.muted, backgroundColor: colours.background },
  inputDirty: { backgroundColor: '#FFF3D6', borderColor: colours.warning },
  inputBad: { borderColor: colours.danger },
  costCell: {
    justifyContent: 'center',
    paddingHorizontal: spacing.sm,
    borderBottomWidth: 1,
    borderColor: colours.mint,
  },
  costText: { fontFamily: fonts.bodyExtraBold },
  autoTag: { alignSelf: 'flex-start', color: colours.primary, fontFamily: fonts.bodyExtraBold },
  bottom: { gap: spacing.sm },
  bottomRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.md,
  },
  saveWrap: { minWidth: 240 },
  link: { minHeight: MIN_TOUCH_TARGET, justifyContent: 'center' },
  linkText: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  pickWrap: { gap: spacing.sm, marginBottom: spacing.lg },
  pickRow: {
    minHeight: MIN_TOUCH_TARGET,
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
  },
});
