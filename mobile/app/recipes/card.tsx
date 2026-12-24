import { Redirect, useLocalSearchParams, useRouter } from 'expo-router';
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';

import type { DishSuggestion, SuggestedItem } from '../../src/api/recipes';
import type { SellItem, StockItem } from '../../src/api/stock';
import { useAuth } from '../../src/auth/AuthContext';
import { can } from '../../src/auth/permissions';
import { guessUnit } from '../../src/forms/unitGuess';
import { formatRupees } from '../../src/format';
import { SayRecipeSheet, type Understood } from '../../src/recipes/SayRecipeSheet';
import { splitMainItems } from '../../src/recipes/mainItems';
import { packFraction, shownAmount, startAmount, stepFor } from '../../src/recipes/cardMath';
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
  ReadError,
  Screen,
  Sheet,
  Small,
  TextField,
} from '../../src/ui';
import { HOME_CONTENT_WIDTH, MIN_TOUCH_TARGET } from '../../src/ui/constants';

const s = strings.recipes.card;
const BASE_UNIT: Record<string, string> = { g: 'g', ml: 'ml', pieces: 'piece', piece: 'piece' };

type Line = {
  key: string;
  stockItemId: number | null;
  /** A suggested item that is not in stock yet: created when the card is saved. */
  newItem?: { name: string; unit: string };
  name: string;
  /** Amount in the item's base unit (g, ml or pieces). */
  amount: number;
  ek: boolean;
  /** A kitchen consumable already on the recipe: kept, never a main item. */
  consumable: boolean;
};

let lineSeq = 0;
const nextKey = () => `line-${(lineSeq += 1)}`;

/** R3 "One dish per card": the recipe flow. Each dish is a card with its main items as big − / +
 * blocks; Skip leaves it "Recipe needed", Save & next saves it and moves on. */
export default function RecipeCards() {
  const router = useRouter();
  const { status, user, businesses, authedFetch } = useAuth();
  const business = businesses[0];
  const params = useLocalSearchParams<{ ids?: string; returnTo?: string }>();
  const returnTo = params.returnTo === 'onboarding' ? 'onboarding' : 'settings';
  const ids = useMemo(
    () =>
      (params.ids ?? '')
        .split(',')
        .map((part) => Number(part))
        .filter((n) => Number.isFinite(n) && n > 0),
    [params.ids],
  );

  const [dishes, setDishes] = useState<SellItem[] | null>(null);
  const [stock, setStock] = useState<StockItem[]>([]);
  const [failed, setFailed] = useState(false);
  const [index, setIndex] = useState(0);
  const [lines, setLines] = useState<Line[]>([]);
  const [extras, setExtras] = useState<SuggestedItem[]>([]);
  const [saved, setSaved] = useState(0);
  const [skipped, setSkipped] = useState(0);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [suggesting, setSuggesting] = useState(false);
  const [picking, setPicking] = useState(false);
  const [showOther, setShowOther] = useState(false);
  const [saying, setSaying] = useState(false);
  const [search, setSearch] = useState('');
  const touchStart = useRef<number | null>(null);

  const stockById = useMemo(() => new Map(stock.map((item) => [item.id, item])), [stock]);

  useEffect(() => {
    if (!business) return;
    Promise.all([
      authedFetch<SellItem[]>(`/businesses/${business.id}/sell-items/`),
      authedFetch<StockItem[]>(`/businesses/${business.id}/stock-items/`),
    ])
      .then(([sellItems, stockItems]) => {
        setStock(stockItems);
        const byId = new Map(sellItems.map((item) => [item.id, item]));
        setDishes(ids.map((id) => byId.get(id)).filter((d): d is SellItem => !!d));
      })
      .catch(() => setFailed(true));
  }, [business, authedFetch, ids]);

  const dish = dishes && index < dishes.length ? dishes[index] : null;

  // Each card starts from what the dish already has: its main items (consumables stay out of view).
  useEffect(() => {
    if (!dish) return;
    setLines(
      dish.ingredients.map((line) => ({
        key: nextKey(),
        stockItemId: line.stock_item,
        name: line.stock_item_name,
        amount: Number(line.quantity),
        ek: false,
        consumable: !!stockById.get(line.stock_item)?.is_consumable,
      })),
    );
    setShowOther(false);
    setExtras([]);
    setError(null);
  }, [dish, stockById]);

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
  const backToList = () => router.replace(`/recipes/best-sellers?returnTo=${returnTo}`);

  function change(key: string, direction: 1 | -1) {
    setLines((current) =>
      current.map((line) => {
        if (line.key !== key) return line;
        const item = line.stockItemId !== null ? stockById.get(line.stockItemId) : undefined;
        const step = item ? stepFor(item) : line.newItem?.unit === 'piece' ? 1 : 10;
        return { ...line, amount: Math.max(step, line.amount + direction * step) };
      }),
    );
  }

  function addStock(item: StockItem) {
    setLines((current) =>
      current.some((l) => l.stockItemId === item.id)
        ? current
        : [
            ...current,
            {
              key: nextKey(),
              stockItemId: item.id,
              name: item.name,
              amount: startAmount(item),
              ek: false,
              consumable: false,
            },
          ],
    );
    setPicking(false);
    setSearch('');
  }

  async function createAndAdd(name: string) {
    if (!business) return;
    try {
      const unit = guessUnit(name, '') ?? 'g';
      const [created] = await authedFetch<StockItem[]>(
        `/businesses/${business.id}/stock-items/bulk/`,
        {
          method: 'POST',
          body: { items: [{ name: name.trim(), unit }] },
        },
      );
      setStock((current) => [...current, created]);
      addStock(created);
    } catch {
      setError(s.saveFailed);
    }
  }

  function addSuggestion(suggested: SuggestedItem, fromExtras = false) {
    const item = suggested.matched_stock_item_id
      ? stockById.get(suggested.matched_stock_item_id)
      : undefined;
    const base = BASE_UNIT[suggested.unit] ?? 'g';
    setLines((current) =>
      current.some((l) => l.name.toLowerCase() === suggested.name.toLowerCase())
        ? current
        : [
            ...current,
            {
              key: nextKey(),
              stockItemId: item?.id ?? null,
              newItem: item ? undefined : { name: suggested.name, unit: base },
              name: item?.name ?? suggested.name,
              amount: Math.max(1, Math.round(suggested.amount)),
              ek: true,
              consumable: false,
            },
          ],
    );
    if (fromExtras) setExtras((current) => current.filter((e) => e !== suggested));
  }

  async function suggest() {
    if (!business || !dish) return;
    setSuggesting(true);
    setError(null);
    try {
      const response = await authedFetch<{ dishes: DishSuggestion[] }>(
        `/businesses/${business.id}/ai/recipe-suggestions/`,
        { method: 'POST', body: { dish_ids: [dish.id] } },
      );
      const first = response.dishes[0];
      if (first) {
        first.ingredients.forEach((item) => addSuggestion(item));
        setExtras(first.extras);
      }
    } catch {
      setError(s.suggestFailed);
    } finally {
      setSuggesting(false);
    }
  }

  /** "Edit" from Say it: the understood lines go onto this card for the owner to adjust. */
  function applySpoken(result: Understood) {
    setLines((current) => {
      let next = [...current];
      for (const spoken of result.lines) {
        const amount = Number(spoken.base_quantity);
        if (!(amount > 0)) continue;
        const item = spoken.matched_stock_item_id
          ? stockById.get(spoken.matched_stock_item_id)
          : undefined;
        next = next.filter(
          (l) =>
            !(
              (item && l.stockItemId === item.id) ||
              (!item && l.name.toLowerCase() === spoken.name.toLowerCase())
            ),
        );
        next.push({
          key: nextKey(),
          stockItemId: item?.id ?? null,
          newItem: item ? undefined : { name: spoken.name, unit: spoken.base_unit },
          name: item?.name ?? spoken.name,
          amount,
          ek: false,
          consumable: spoken.consumable,
        });
      }
      return next;
    });
  }

  function advance() {
    setIndex((i) => i + 1);
  }

  async function saveAndNext() {
    if (!business || !dish) return;
    if (!lines.some((line) => !line.consumable)) {
      setError(s.needOne);
      return;
    }
    setBusy(true);
    setError(null);
    try {
      const resolved: { stock_item: number; quantity: string; entry_unit: null }[] = [];
      for (const line of lines) {
        let stockId = line.stockItemId;
        if (stockId === null && line.newItem) {
          const [created] = await authedFetch<StockItem[]>(
            `/businesses/${business.id}/stock-items/bulk/`,
            {
              method: 'POST',
              body: { items: [{ name: line.newItem.name, unit: line.newItem.unit }] },
            },
          );
          setStock((current) => [...current, created]);
          stockId = created.id;
        }
        if (stockId !== null) {
          resolved.push({ stock_item: stockId, quantity: String(line.amount), entry_unit: null });
        }
      }
      // Every line is saved, the "Other items" too: nothing is dropped unless the owner removed it.
      await authedFetch(`/businesses/${business.id}/sell-items/${dish.id}/`, {
        method: 'PATCH',
        body: { ingredients: resolved },
      });
      setSaved((n) => n + 1);
      advance();
    } catch {
      setError(s.saveFailed);
    } finally {
      setBusy(false);
    }
  }

  function skip() {
    setSkipped((n) => n + 1);
    advance();
  }

  const total = dishes?.length ?? 0;
  const finished = dishes !== null && index >= total;
  const key = search.trim().toLowerCase();
  const pickList = stock.filter(
    (item) =>
      item.active !== false &&
      !item.is_consumable &&
      !lines.some((l) => l.stockItemId === item.id) &&
      (!key || item.name.toLowerCase().includes(key)),
  );
  const exact = stock.some((item) => item.name.trim().toLowerCase() === key);
  // The three costliest lines are the main items; the rest are kept under "Other items".
  const { main, other } = splitMainItems(
    lines.map((line) => {
      const item = line.stockItemId !== null ? stockById.get(line.stockItemId) : undefined;
      const price = Number(item?.last_unit_price ?? item?.usual_price);
      return {
        row: line,
        consumable: line.consumable,
        cost: item && Number.isFinite(price) ? price * line.amount : null,
      };
    }),
  );

  return (
    <AppShell active="settings">
      <Screen
        maxWidth={HOME_CONTENT_WIDTH}
        bottomBar={
          dish ? (
            <View style={styles.bottomBar}>
              <View style={styles.bottomButton}>
                <Button label={s.skip} variant="secondary" onPress={skip} disabled={busy} />
              </View>
              <View style={styles.bottomButton}>
                <Button label={s.saveNext} onPress={() => void saveAndNext()} loading={busy} />
              </View>
            </View>
          ) : finished ? (
            <View style={styles.bottomBar}>
              <View style={styles.bottomButton}>
                <Button
                  label={skipped > 0 ? s.back : s.allDone(total)}
                  onPress={skipped > 0 ? backToList : leave}
                />
              </View>
            </View>
          ) : undefined
        }
      >
        {failed ? (
          <ReadError
            onRetry={() =>
              router.replace(`/recipes/card?ids=${ids.join(',')}&returnTo=${returnTo}`)
            }
            loading={false}
          />
        ) : dishes === null ? (
          <ActivityIndicator color={colours.primary} />
        ) : finished ? (
          <View style={styles.cardBox}>
            <Heading level={2}>{s.allDone(total)}</Heading>
            <Body style={styles.muted}>
              {`${saved} saved${skipped > 0 ? `, ${skipped} skipped (still Recipe needed)` : ''}.`}
            </Body>
          </View>
        ) : dish ? (
          <View
            style={styles.cardBox}
            onTouchStart={(e) => {
              touchStart.current = e.nativeEvent.pageX;
            }}
            onTouchEnd={(e) => {
              // Swipe left = Skip.
              if (touchStart.current !== null && e.nativeEvent.pageX - touchStart.current < -90)
                skip();
              touchStart.current = null;
            }}
          >
            <Small style={styles.step}>{s.dishOf(index + 1, total)}</Small>
            <View style={styles.dots} accessibilityElementsHidden>
              {Array.from({ length: total }, (_, n) => (
                <View
                  key={n}
                  style={[styles.dot, n < index && styles.dotDone, n === index && styles.dotNow]}
                />
              ))}
            </View>
            <Small style={styles.muted}>
              {[dish.group, formatRupees(dish.selling_price)].filter(Boolean).join(' · ')}
            </Small>
            <Heading level={2}>{dish.name}</Heading>
            <Body style={styles.question}>{s.question}</Body>

            {main.length === 0 ? <Small style={styles.muted}>{s.noItems}</Small> : null}
            {main.map((line) => {
              const item = line.stockItemId !== null ? stockById.get(line.stockItemId) : undefined;
              const unit = item?.unit ?? line.newItem?.unit ?? 'g';
              const fraction = item ? packFraction(line.amount, item) : null;
              return (
                <View key={line.key} style={styles.block}>
                  <View style={styles.blockHead}>
                    <View style={styles.blockTitle}>
                      <Body style={styles.itemName}>{line.name}</Body>
                      {line.ek ? <Small style={styles.tag}>{s.suggestedTag}</Small> : null}
                    </View>
                    <Pressable
                      accessibilityRole="button"
                      accessibilityLabel={`${s.remove} ${line.name}`}
                      onPress={() =>
                        setLines((current) => current.filter((l) => l.key !== line.key))
                      }
                      style={styles.removeButton}
                    >
                      <Icon name="delete" size={18} colour={colours.danger} />
                    </Pressable>
                  </View>
                  <View style={styles.stepper}>
                    <Pressable
                      accessibilityRole="button"
                      accessibilityLabel={`${s.less} ${line.name}`}
                      onPress={() => change(line.key, -1)}
                      style={styles.stepButton}
                    >
                      <Heading level={2}>−</Heading>
                    </Pressable>
                    <Heading level={2} style={styles.amount}>
                      {shownAmount(line.amount, unit)}
                    </Heading>
                    <Pressable
                      accessibilityRole="button"
                      accessibilityLabel={`${s.more} ${line.name}`}
                      onPress={() => change(line.key, 1)}
                      style={styles.stepButton}
                    >
                      <Heading level={2}>+</Heading>
                    </Pressable>
                  </View>
                  {fraction ? <Small style={styles.muted}>{fraction}</Small> : null}
                </View>
              );
            })}

            {other.length > 0 ? (
              <View style={styles.otherBox}>
                <View style={styles.blockHead}>
                  <Pressable
                    accessibilityRole="button"
                    accessibilityState={{ expanded: showOther }}
                    onPress={() => setShowOther((open) => !open)}
                    style={styles.otherToggle}
                  >
                    <Small style={styles.otherTitle}>
                      {strings.mainItems.otherItems(other.length)}
                    </Small>
                    <Small style={styles.linkText}>
                      {showOther ? strings.mainItems.hide : strings.mainItems.show}
                    </Small>
                  </Pressable>
                  <Pressable
                    accessibilityRole="button"
                    onPress={() =>
                      setLines((current) =>
                        current.filter((l) => !other.some((o) => o.key === l.key)),
                      )
                    }
                    style={styles.removeButton}
                  >
                    <Small style={styles.removeAllText}>{strings.mainItems.removeAll}</Small>
                  </Pressable>
                </View>
                {showOther
                  ? other.map((line) => {
                      const item =
                        line.stockItemId !== null ? stockById.get(line.stockItemId) : undefined;
                      return (
                        <Small key={line.key} style={styles.muted}>
                          {`${line.name} · ${shownAmount(line.amount, item?.unit ?? line.newItem?.unit ?? 'g')}`}
                        </Small>
                      );
                    })
                  : null}
              </View>
            ) : null}

            {extras.length > 0 ? (
              <View style={styles.extraRow}>
                {extras.map((extra) => (
                  <Pressable
                    key={extra.name}
                    accessibilityRole="button"
                    accessibilityLabel={`${s.addExtra} ${extra.name}`}
                    onPress={() => addSuggestion(extra, true)}
                    style={styles.extra}
                  >
                    <Small style={styles.extraText}>{`${s.addExtra} ${extra.name}`}</Small>
                  </Pressable>
                ))}
              </View>
            ) : null}

            <View style={styles.actions}>
              <Pressable
                accessibilityRole="button"
                onPress={() => setPicking(true)}
                style={styles.link}
              >
                <Small style={styles.linkText}>{s.somethingElse}</Small>
              </Pressable>
              <Pressable
                accessibilityRole="button"
                onPress={() => setSaying(true)}
                style={styles.link}
              >
                <Small style={styles.linkText}>{strings.recipes.say.button}</Small>
              </Pressable>
              <Pressable
                accessibilityRole="button"
                onPress={() => void suggest()}
                disabled={suggesting}
                style={styles.link}
              >
                <Small style={styles.linkText}>{suggesting ? s.suggesting : s.suggestWithAi}</Small>
              </Pressable>
            </View>
            {error ? <Banner kind="error">{error}</Banner> : null}
          </View>
        ) : null}
      </Screen>

      <SayRecipeSheet
        visible={saying}
        onClose={() => setSaying(false)}
        sellItemId={dish?.id ?? null}
        onEdit={applySpoken}
        onSaved={() => {
          setSaying(false);
          setSaved((n) => n + 1);
          advance();
        }}
      />

      <Sheet visible={picking} onClose={() => setPicking(false)} title={s.pickTitle}>
        <View style={styles.pickWrap}>
          <TextField
            label={s.search}
            value={search}
            onChangeText={setSearch}
            clearable
            placeholder={s.search}
          />
          {search.trim() && !exact ? (
            <Button
              label={s.create(search.trim())}
              variant="secondary"
              onPress={() => void createAndAdd(search)}
            />
          ) : null}
          {pickList.slice(0, 40).map((item) => (
            <Pressable
              key={item.id}
              accessibilityRole="button"
              onPress={() => addStock(item)}
              style={styles.pickRow}
            >
              <Body>{item.name}</Body>
            </Pressable>
          ))}
        </View>
      </Sheet>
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
  cardBox: {
    gap: spacing.md,
    padding: spacing.lg,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.lg,
    backgroundColor: colours.card,
  },
  step: { fontFamily: fonts.bodyExtraBold, color: colours.primary },
  dots: { flexDirection: 'row', gap: spacing.xs, flexWrap: 'wrap' },
  dot: { width: 10, height: 10, borderRadius: 5, backgroundColor: colours.mint },
  dotDone: { backgroundColor: colours.primary },
  dotNow: { borderWidth: 2, borderColor: colours.primary, backgroundColor: colours.card },
  question: { fontFamily: fonts.bodyExtraBold },
  block: {
    gap: spacing.sm,
    padding: spacing.md,
    borderRadius: radii.md,
    backgroundColor: colours.background,
    borderWidth: 2,
    borderColor: colours.mint,
  },
  blockHead: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  blockTitle: { flex: 1, minWidth: 0, gap: spacing.xs },
  itemName: { fontFamily: fonts.bodyExtraBold },
  tag: {
    alignSelf: 'flex-start',
    color: colours.primary,
    fontFamily: fonts.bodyExtraBold,
    paddingHorizontal: spacing.sm,
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
  },
  otherBox: {
    gap: spacing.sm,
    padding: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
  },
  otherToggle: {
    flex: 1,
    minHeight: MIN_TOUCH_TARGET,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
  },
  otherTitle: { fontFamily: fonts.bodyExtraBold },
  removeAllText: { color: colours.danger, fontFamily: fonts.bodyExtraBold },
  removeButton: {
    width: MIN_TOUCH_TARGET,
    height: MIN_TOUCH_TARGET,
    alignItems: 'center',
    justifyContent: 'center',
  },
  stepper: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.md,
  },
  stepButton: {
    width: 56,
    height: 56,
    borderRadius: 28,
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 2,
    borderColor: colours.primary,
    backgroundColor: colours.card,
  },
  amount: { flex: 1, textAlign: 'center' },
  extraRow: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  extra: {
    minHeight: MIN_TOUCH_TARGET,
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
    borderWidth: 2,
    borderColor: colours.primary,
    borderRadius: radii.pill,
  },
  extraText: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  actions: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.lg },
  link: { minHeight: MIN_TOUCH_TARGET, justifyContent: 'center' },
  linkText: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  bottomBar: { flexDirection: 'row', gap: spacing.md },
  bottomButton: { flex: 1 },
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
