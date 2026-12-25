import { Redirect, useNavigation, useRouter } from 'expo-router';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Platform,
  Pressable,
  StyleSheet,
  TextInput,
  useWindowDimensions,
  View,
} from 'react-native';

import type { SizeGroups } from '../../src/api/recipes';
import type { StockItem } from '../../src/api/stock';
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
  Icon,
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
// R5 sizes: an amount cell 76x36, the dish column 220, the cost column 110, 8px between cells.
const CELL_W = 76;
const CELL_H = 36;
const GAP = 8;
const NAME_W = 220;
const COST_W = 110;
const ROW_H = 48;
const CAT_H = 28;
const HEAD_H = 56;

/** Web-only CSS the native style types do not know about (the grid is a laptop screen). */
const css = (style: Record<string, unknown>) => style as never;
const stickyLeft = css({ position: 'sticky', left: 0 });
const stickyRight = css({ position: 'sticky', right: 0 });
const stickyTop = css({ position: 'sticky', top: 0 });

/** A hover tooltip (the native `title` attribute): react-native-web does not forward `title`. */
function Tip({ text, children }: { text: string; children: React.ReactNode }) {
  if (Platform.OS !== 'web' || !text) return <>{children}</>;
  return React.createElement('div', { title: text, style: { display: 'contents' } }, children);
}

type GStock = {
  id: number;
  name: string;
  unit: string;
  unit_family: string;
  is_consumable: boolean;
  usual_price: string | null;
  last_unit_price: string | null;
  pack_size_base_qty: string | null;
  pack_name: string;
};
type GDish = {
  id: number;
  name: string;
  group: string;
  selling_price: string;
  lines: { stock_item: number; quantity: string }[];
};
type GridData = {
  dishes: GDish[];
  stock: GStock[];
  size_groups: SizeGroups['groups'];
  can_edit_prices: boolean;
};

type Cells = Record<number, Record<number, string>>;
type AutoInfo = { baseId: number; ratio: number; manual: boolean };
type Row = { kind: 'head'; label: string } | { kind: 'dish'; dish: GDish; index: number };

const parse = (text: string | undefined): number | null => {
  if (text === undefined || text.trim() === '') return null;
  const n = Number(text.trim().replace(',', '.'));
  return Number.isFinite(n) && n >= 0 ? n : NaN;
};

const priceOf = (item: GStock): number | null => {
  const raw = item.last_unit_price ?? item.usual_price;
  return raw === null ? null : Number(raw);
};

/** What the owner types a price in: per pack when the item has a pack size, else per kg / L / piece.
 * `perBase` turns the typed price into the stored price per base unit (g, ml, piece). */
function priceUnitFor(item: GStock): { label: string; perBase: number } {
  const pack = Number(item.pack_size_base_qty);
  if (pack > 0) return { label: s.perPack(item.pack_name || 'pack'), perBase: 1 / pack };
  if (item.unit_family === 'weight') return { label: s.perKg, perBase: 1 / 1000 };
  if (item.unit_family === 'volume') return { label: s.perLitre, perBase: 1 / 1000 };
  return { label: s.perUnit(item.unit), perBase: 1 };
}
const roundPrice = (n: number) => String(Math.round(n * 100) / 100);

/** R5 "Recipe grid": every dish a row, every main stock item a column, an amount per plate in each
 * cell. Laptop only. One call loads it (GET recipes/grid/); save sends the changed dishes in one call. */
export default function RecipeGrid() {
  const router = useRouter();
  const navigation = useNavigation();
  const { width } = useWindowDimensions();
  const { status, user, businesses, authedFetch } = useAuth();
  const business = businesses[0];

  const [dishes, setDishes] = useState<GDish[] | null>(null);
  const [stock, setStock] = useState<GStock[]>([]);
  const [groups, setGroups] = useState<SizeGroups['groups']>([]);
  const [canPrice, setCanPrice] = useState(false);
  const [failed, setFailed] = useState(false);
  const [cells, setCells] = useState<Cells>({});
  const [orig, setOrig] = useState<Cells>({});
  const [manualLocal, setManualLocal] = useState<Set<number>>(new Set());
  const [filter, setFilter] = useState<'all' | 'needed'>('all');
  const [category, setCategory] = useState<string | null>(null);
  const [pickingCategory, setPickingCategory] = useState(false);
  const [search, setSearch] = useState('');
  const [extraCols, setExtraCols] = useState<number[]>([]);
  const [picking, setPicking] = useState(false);
  const [pickSearch, setPickSearch] = useState('');
  const [priceFor, setPriceFor] = useState<{ ids: number[] } | null>(null);
  const [priceText, setPriceText] = useState<Record<number, string>>({});
  const [priceError, setPriceError] = useState<string | null>(null);
  const [priceBusy, setPriceBusy] = useState(false);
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
    authedFetch<GridData>(`/businesses/${business.id}/recipes/grid/`)
      .then((data) => {
        const byId = new Map(data.stock.map((i) => [i.id, i]));
        const start: Cells = {};
        for (const dish of data.dishes) {
          start[dish.id] = {};
          for (const line of dish.lines) {
            if (!byId.has(line.stock_item) || byId.get(line.stock_item)?.is_consumable) continue;
            start[dish.id][line.stock_item] = String(Number(line.quantity));
          }
        }
        setStock(data.stock);
        setGroups(data.size_groups);
        setCanPrice(data.can_edit_prices);
        setDishes(data.dishes);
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
    for (const group of groups) {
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
    (dish: GDish) => !Object.values(orig[dish.id] ?? {}).some((v) => (parse(v) ?? 0) > 0),
    [orig],
  );

  const visible = useMemo(() => {
    const key = search.trim().toLowerCase();
    return (dishes ?? [])
      .filter((d) => (filter === 'needed' ? needed(d) : true))
      .filter((d) => category === null || (d.group || 'Other') === category)
      .filter((d) => !key || d.name.toLowerCase().includes(key))
      .sort(
        (a, b) =>
          (a.group || 'Other').localeCompare(b.group || 'Other') || a.name.localeCompare(b.name),
      );
  }, [dishes, filter, category, search, needed]);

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
        const price = priceOf(item);
        return {
          stockId: id,
          name: item.name,
          consumable: false,
          cost: price === null ? null : amount * price,
        };
      }),
    }));
    return gridColumnIds(gridDishes, extraCols)
      .map((id) => stockById.get(id))
      .filter((item): item is GStock => !!item && !item.is_consumable);
  }, [visible, usedItems, amountOf, stockById, extraCols]);

  const isDirty = (dishId: number, stockId: number) =>
    (cells[dishId]?.[stockId] ?? '') !== (orig[dishId]?.[stockId] ?? '') && !isAuto(dishId);
  const dirtyDishes = useMemo(() => {
    const ids: number[] = [];
    for (const dish of dishes ?? []) {
      const a = cells[dish.id] ?? {};
      const b = orig[dish.id] ?? {};
      const keys = new Set([...Object.keys(a), ...Object.keys(b)]);
      if ([...keys].some((k) => (a[Number(k)] ?? '') !== (b[Number(k)] ?? ''))) ids.push(dish.id);
    }
    return ids;
  }, [dishes, cells, orig]);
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

  function costOf(dishId: number): { total: number; missing: GStock[]; pct: number } {
    let total = 0;
    const missing: GStock[] = [];
    for (const id of usedItems(dishId)) {
      const item = stockById.get(id)!;
      const amount = parse(amountOf(dishId, id)) ?? 0;
      const price = priceOf(item);
      if (price === null) missing.push(item);
      else if (Number.isFinite(price)) total += amount * price;
    }
    const selling = Number(dishes?.find((d) => d.id === dishId)?.selling_price);
    // A runaway figure (a price typed per kg against grams) is capped so the cell stays one line.
    const pct = selling > 0 ? Math.min(999, Math.round((total / selling) * 100)) : 0;
    return { total, missing, pct };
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
        { method: 'POST', body: { recipes } },
      );
      setToast(s.saved(result.saved));
      load();
    } catch {
      setError(strings.recipes.card.saveFailed);
    } finally {
      setSaving(false);
    }
  }

  async function addColumn(item: GStock) {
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
      const mapped: GStock = {
        id: created.id,
        name: created.name,
        unit: created.unit,
        unit_family: created.unit_family,
        is_consumable: !!created.is_consumable,
        usual_price: created.usual_price,
        last_unit_price: created.last_unit_price ?? null,
        pack_size_base_qty: created.pack_size_base_qty ?? null,
        pack_name: created.pack_name ?? '',
      };
      setStock((current) => [...current, mapped]);
      void addColumn(mapped);
    } catch {
      setError(strings.recipes.card.saveFailed);
    }
  }

  function openPrice(ids: number[]) {
    setPriceFor({ ids });
    setPriceText({});
    setPriceError(null);
  }

  async function savePrices() {
    if (!business || !priceFor) return;
    const updates: { id: number; perBase: number }[] = [];
    for (const id of priceFor.ids) {
      const item = stockById.get(id);
      const typed = parse(priceText[id]);
      if (!item || typed === null) continue;
      if (Number.isNaN(typed)) {
        setPriceError(s.badAmount);
        return;
      }
      updates.push({ id, perBase: typed * priceUnitFor(item).perBase });
    }
    if (updates.length === 0) {
      setPriceFor(null);
      return;
    }
    setPriceBusy(true);
    setPriceError(null);
    try {
      for (const update of updates) {
        await authedFetch(`/businesses/${business.id}/stock-items/${update.id}/`, {
          method: 'PATCH',
          body: { usual_price: update.perBase.toFixed(4) },
        });
      }
      // The new price reaches every dish that uses the item at once: costs come from the stock list.
      setStock((current) =>
        current.map((item) => {
          const hit = updates.find((u) => u.id === item.id);
          return hit ? { ...item, usual_price: hit.perBase.toFixed(4) } : item;
        }),
      );
      setPriceFor(null);
    } catch {
      setPriceError(s.priceFailed);
    } finally {
      setPriceBusy(false);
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
      !i.is_consumable &&
      !columns.some((c) => c.id === i.id) &&
      (!pickSearch.trim() || i.name.toLowerCase().includes(pickSearch.trim().toLowerCase())),
  );
  const exactPick = stock.some(
    (i) => i.name.trim().toLowerCase() === pickSearch.trim().toLowerCase(),
  );
  const tableWidth = NAME_W + columns.length * (CELL_W + GAP) + GAP + COST_W;
  const goBack = () =>
    dirtyCount > 0 ? setLeave({ to: '/settings/sell' }) : router.replace('/settings/sell');
  const priceItems = (priceFor?.ids ?? [])
    .map((id) => stockById.get(id))
    .filter(Boolean) as GStock[];

  return (
    <AppShell active="settings">
      <Screen maxWidth={1400} fit>
        <View style={styles.page}>
          <View style={styles.headerBar}>
            <View style={styles.headerLeft}>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={s.backAria}
                onPress={goBack}
                style={styles.backBtn}
              >
                <View style={styles.flip}>
                  <Icon name="chevronRight" size={22} colour={colours.primary} />
                </View>
              </Pressable>
              <View style={styles.headerText}>
                <Heading level={1}>{s.title}</Heading>
                <Small style={styles.muted}>{s.hint}</Small>
              </View>
            </View>
            <View style={styles.headerRight}>
              <View style={styles.headerBtn}>
                <Button
                  label={s.addColumn}
                  variant="secondary"
                  compact
                  onPress={() => setPicking(true)}
                />
              </View>
              <View style={styles.headerBtn}>
                <Button
                  label={dirtyCount > 0 ? s.saveN(dirtyCount) : s.nothingToSave}
                  compact
                  onPress={() => void save()}
                  disabled={dirtyCount === 0}
                  loading={saving}
                />
              </View>
            </View>
          </View>
          {toast ? <Banner kind="success">{toast}</Banner> : null}
          {error ? <Banner kind="error">{error}</Banner> : null}

          <View style={styles.filters}>
            {(['all', 'needed'] as const).map((key) => {
              const on = filter === key;
              return (
                <Pressable
                  key={key}
                  accessibilityRole="button"
                  accessibilityState={{ selected: on }}
                  onPress={() => setFilter(key)}
                  style={[styles.chip, on && styles.chipOn]}
                >
                  <Small style={[styles.chipText, on && styles.chipTextOn]}>
                    {key === 'all' ? s.filterAll : s.filterNeeded}
                  </Small>
                </Pressable>
              );
            })}
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={s.category}
              onPress={() => setPickingCategory(true)}
              style={[styles.chip, styles.dropdown, category !== null && styles.chipOn]}
            >
              <Small style={styles.chipText}>{category ?? s.category}</Small>
              <Icon name="chevronDown" size={16} colour={colours.muted} />
            </Pressable>
            <TextInput
              accessibilityLabel={s.search}
              placeholder={s.search}
              placeholderTextColor={colours.muted}
              value={search}
              onChangeText={setSearch}
              style={styles.search}
            />
          </View>

          {failed ? (
            <ReadError onRetry={load} loading={false} />
          ) : dishes === null ? (
            <View style={styles.table}>
              {Array.from({ length: 9 }, (_, i) => (
                <View key={i} style={[styles.skeletonRow, { height: ROW_H }]}>
                  <View style={[styles.skeleton, { width: 150 }]} />
                  <View style={[styles.skeleton, { width: 520, opacity: 0.6 }]} />
                  <View style={[styles.skeleton, { width: 60 }]} />
                </View>
              ))}
            </View>
          ) : rows.length === 0 ? (
            <Body style={styles.muted}>{s.empty}</Body>
          ) : (
            <View style={[styles.table, css({ overflow: 'auto' })]}>
              <View style={{ minWidth: tableWidth }}>
                {/* Sticky header: the dish column, the item columns, the cost column. */}
                <View style={[styles.headRow, stickyTop]}>
                  <View style={[styles.nameHead, stickyLeft]}>
                    <Small style={styles.colName}>{s.dish}</Small>
                  </View>
                  {columns.map((col) => {
                    const unpriced = priceOf(col) === null;
                    return (
                      <View key={col.id} style={styles.colHead}>
                        <Tip text={`${col.name} (${col.unit})`}>
                          <Small style={styles.colName} numberOfLines={2}>
                            {col.name}
                          </Small>
                        </Tip>
                        <View style={styles.unitRow}>
                          <Small style={styles.unit}>{col.unit}</Small>
                          {unpriced && canPrice ? (
                            <Pressable
                              accessibilityRole="button"
                              accessibilityLabel={s.priceMissingAria(col.name)}
                              onPress={() => openPrice([col.id])}
                            >
                              <Small style={styles.priceMark}>{s.priceMissingMarker}</Small>
                            </Pressable>
                          ) : null}
                        </View>
                      </View>
                    );
                  })}
                  {columns.length === 0 ? <Small style={styles.muted}>{s.noColumns}</Small> : null}
                  <View style={styles.fill} />
                  <View style={[styles.costHead, stickyRight]}>
                    <Small style={styles.colName} numberOfLines={2}>
                      {s.cost}
                    </Small>
                  </View>
                </View>

                {rows.map((row, i) =>
                  row.kind === 'head' ? (
                    <View key={`h${i}`} style={styles.catRow}>
                      <View style={[styles.catLabel, stickyLeft]}>
                        <Small style={styles.catText}>{row.label}</Small>
                      </View>
                    </View>
                  ) : (
                    <DishRow
                      key={row.dish.id}
                      dish={row.dish}
                      index={row.index}
                      columns={columns}
                      auto={isAuto(row.dish.id)}
                      amountOf={amountOf}
                      isDirty={isDirty}
                      setCell={setCell}
                      refs={refs}
                      caret={caret}
                      focusCell={focusCell}
                      cost={costOf(row.dish.id)}
                      hasAny={usedItems(row.dish.id).length > 0}
                      canPrice={canPrice}
                      onPrice={(ids) => openPrice(ids)}
                    />
                  ),
                )}
              </View>
            </View>
          )}
        </View>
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

      <Sheet visible={pickingCategory} onClose={() => setPickingCategory(false)} title={s.category}>
        <View style={styles.pickWrap}>
          {([null, ...categories] as (string | null)[]).map((name) => (
            <Pressable
              key={name ?? 'all'}
              accessibilityRole="button"
              accessibilityState={{ selected: category === name }}
              onPress={() => {
                setCategory(name);
                setPickingCategory(false);
              }}
              style={[styles.pickRow, category === name && styles.chipOn]}
            >
              <Body>{name ?? s.allCategories}</Body>
            </Pressable>
          ))}
        </View>
      </Sheet>

      <Sheet visible={priceFor !== null} onClose={() => setPriceFor(null)} title={s.priceTitle}>
        <View style={styles.pickWrap}>
          <Small style={styles.muted}>{s.priceHelp}</Small>
          {priceItems.map((item) => {
            const unit = priceUnitFor(item);
            const last = item.last_unit_price === null ? null : Number(item.last_unit_price);
            return (
              <View key={item.id} style={styles.priceRow}>
                <TextField
                  label={`${item.name} (${unit.label})`}
                  value={priceText[item.id] ?? ''}
                  onChangeText={(t) => setPriceText((cur) => ({ ...cur, [item.id]: t }))}
                  keyboardType="decimal-pad"
                />
                {last !== null ? (
                  <Button
                    label={s.priceFromBill}
                    variant="link"
                    onPress={() =>
                      setPriceText((cur) => ({
                        ...cur,
                        [item.id]: roundPrice(last / unit.perBase),
                      }))
                    }
                  />
                ) : null}
              </View>
            );
          })}
          {priceError ? <Banner kind="error">{priceError}</Banner> : null}
          <Button label={s.priceSave} onPress={() => void savePrices()} loading={priceBusy} />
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

type DishRowProps = {
  dish: GDish;
  index: number;
  columns: GStock[];
  auto: boolean;
  amountOf: (dishId: number, stockId: number) => string;
  isDirty: (dishId: number, stockId: number) => boolean;
  setCell: (dishId: number, stockId: number, text: string) => void;
  refs: React.MutableRefObject<Map<string, TextInput>>;
  caret: React.MutableRefObject<{ start: number; end: number }>;
  focusCell: (row: number, col: number) => void;
  cost: { total: number; missing: GStock[]; pct: number };
  hasAny: boolean;
  canPrice: boolean;
  onPrice: (ids: number[]) => void;
};

/** One dish: name (sticky left), an amount cell per column, cost (sticky right). 48px high. */
function DishRow(p: DishRowProps) {
  const { dish, columns } = p;
  const unknown = p.cost.missing.length > 0;
  const names = p.cost.missing.map((m) => m.name).join(', ');
  return (
    <View style={styles.dishRow}>
      <View style={[styles.nameCell, stickyLeft]}>
        <Tip text={dish.name}>
          <View style={styles.nameLine}>
            <Body style={styles.dishName} numberOfLines={2}>
              {dish.name}
            </Body>
            {p.auto ? <Small style={styles.autoTag}>{s.auto}</Small> : null}
          </View>
        </Tip>
      </View>
      {columns.map((col, c) => {
        const text = p.amountOf(dish.id, col.id);
        const bad = Number.isNaN(parse(text));
        const filled = !!text.trim();
        return (
          <TextInput
            key={col.id}
            ref={(el) => {
              const key = `${p.index}:${c}`;
              if (el) p.refs.current.set(key, el);
              else p.refs.current.delete(key);
            }}
            accessibilityLabel={`${dish.name}, ${col.name} (${col.unit})`}
            value={text}
            onChangeText={(t) => p.setCell(dish.id, col.id, t)}
            keyboardType="decimal-pad"
            selectTextOnFocus
            onSelectionChange={(e) => {
              p.caret.current = e.nativeEvent.selection;
            }}
            onSubmitEditing={() => p.focusCell(p.index + 1, c)}
            onKeyPress={(e) => {
              const key = e.nativeEvent.key;
              const atStart = p.caret.current.start === 0 && p.caret.current.end === 0;
              const atEnd = p.caret.current.start >= text.length;
              if (key === 'ArrowDown') p.focusCell(p.index + 1, c);
              else if (key === 'ArrowUp') p.focusCell(p.index - 1, c);
              else if (key === 'ArrowLeft' && atStart) p.focusCell(p.index, c - 1);
              else if (key === 'ArrowRight' && atEnd) p.focusCell(p.index, c + 1);
            }}
            style={[
              styles.input,
              filled && styles.inputFilled,
              p.auto && styles.inputAuto,
              p.isDirty(dish.id, col.id) && styles.inputDirty,
              bad && styles.inputBad,
            ]}
          />
        );
      })}
      <View style={styles.fill} />
      <View style={[styles.costCell, stickyRight]}>
        {!p.hasAny ? null : unknown ? (
          <Tip text={s.noPrice(names)}>
            {p.canPrice ? (
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={s.addPrices}
                onPress={() => p.onPrice(p.cost.missing.map((m) => m.id))}
              >
                <Small style={styles.costText}>—</Small>
              </Pressable>
            ) : (
              <Small style={styles.costText}>—</Small>
            )}
          </Tip>
        ) : (
          <Small style={styles.costText} numberOfLines={1}>
            {s.costValue(
              p.cost.total >= 10000
                ? `₹${(p.cost.total / 1000).toFixed(1)}k`
                : formatRupees(p.cost.total),
              p.cost.pct,
            )}
          </Small>
        )}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  loading: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colours.background,
  },
  page: { flex: 1, minWidth: 0, gap: spacing.sm },
  muted: { color: colours.muted },
  headerBar: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.md,
  },
  headerLeft: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    flexShrink: 1,
    minWidth: 0,
  },
  headerText: { flexShrink: 1, minWidth: 0 },
  headerRight: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  headerBtn: { width: 170 },
  backBtn: {
    width: MIN_TOUCH_TARGET,
    height: MIN_TOUCH_TARGET,
    alignItems: 'center',
    justifyContent: 'center',
  },
  flip: { transform: [{ rotate: '180deg' }] },
  filters: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  chip: {
    minHeight: 40,
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.pill,
    backgroundColor: colours.card,
  },
  dropdown: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  chipOn: { borderColor: colours.primary, backgroundColor: colours.mint },
  chipText: { fontFamily: fonts.bodyBold },
  chipTextOn: { fontFamily: fonts.bodyExtraBold },
  search: {
    flex: 1,
    maxWidth: 320,
    minHeight: 40,
    paddingHorizontal: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.pill,
    backgroundColor: colours.card,
    color: colours.text,
    fontFamily: fonts.body,
  },
  table: {
    flex: 1,
    minWidth: 0,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    backgroundColor: colours.card,
  },
  skeletonRow: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.lg,
    paddingHorizontal: spacing.md,
  },
  skeleton: { height: 20, borderRadius: radii.sm, backgroundColor: colours.mint },
  headRow: {
    flexDirection: 'row',
    height: HEAD_H,
    zIndex: 4,
    backgroundColor: colours.card,
    borderBottomWidth: 1,
    borderColor: colours.mint,
  },
  nameHead: {
    width: NAME_W,
    justifyContent: 'flex-end',
    paddingHorizontal: spacing.sm,
    paddingBottom: spacing.xs,
    zIndex: 5,
    backgroundColor: colours.card,
  },
  colHead: {
    width: CELL_W,
    marginLeft: GAP,
    justifyContent: 'flex-end',
    paddingBottom: spacing.xs,
  },
  unitRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  unit: { color: colours.muted, fontSize: 12 },
  priceMark: { color: colours.warning, fontFamily: fonts.bodyExtraBold, fontSize: 12 },
  costHead: {
    width: COST_W,
    justifyContent: 'flex-end',
    paddingHorizontal: spacing.sm,
    paddingBottom: spacing.xs,
    zIndex: 5,
    backgroundColor: colours.card,
  },
  fill: { flex: 1, minWidth: GAP },
  colName: { fontFamily: fonts.bodyExtraBold, fontSize: 12, lineHeight: 15 },
  catRow: { height: CAT_H, backgroundColor: colours.mint, justifyContent: 'center' },
  catLabel: { width: NAME_W, paddingHorizontal: spacing.sm, backgroundColor: colours.mint },
  catText: { fontFamily: fonts.bodyExtraBold, color: colours.primary },
  dishRow: {
    flexDirection: 'row',
    alignItems: 'center',
    height: ROW_H,
    borderBottomWidth: 1,
    borderColor: colours.mint,
  },
  nameCell: {
    width: NAME_W,
    height: ROW_H,
    justifyContent: 'center',
    paddingHorizontal: spacing.sm,
    zIndex: 2,
    backgroundColor: colours.card,
  },
  nameLine: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  dishName: { fontFamily: fonts.bodyExtraBold, fontSize: 14, lineHeight: 17, flexShrink: 1 },
  autoTag: { color: colours.primary, fontFamily: fonts.bodyExtraBold, fontSize: 11 },
  input: {
    width: CELL_W,
    height: CELL_H,
    marginLeft: GAP,
    padding: 0,
    textAlign: 'center',
    borderWidth: 1,
    borderColor: colours.gridEmptyBorder,
    borderRadius: radii.sm,
    color: colours.text,
    fontFamily: fonts.bodyExtraBold,
    fontSize: 14,
    backgroundColor: colours.card,
  },
  inputFilled: { backgroundColor: colours.gridFilled, borderColor: colours.gridFilledBorder },
  inputAuto: { color: colours.muted, opacity: 0.75 },
  inputDirty: { borderWidth: 2, borderColor: colours.gridChanged },
  inputBad: { borderWidth: 2, borderColor: colours.danger },
  costCell: {
    width: COST_W,
    height: ROW_H,
    justifyContent: 'center',
    paddingHorizontal: spacing.xs,
    zIndex: 2,
    backgroundColor: colours.card,
  },
  costText: { fontFamily: fonts.bodyExtraBold, fontSize: 13 },
  pickWrap: { gap: spacing.sm, marginBottom: spacing.lg },
  pickRow: {
    minHeight: MIN_TOUCH_TARGET,
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
  },
  priceRow: { gap: spacing.xs },
});
