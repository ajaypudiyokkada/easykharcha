import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Pressable, ScrollView, StyleSheet, TextInput, View } from 'react-native';

import type { SellItem } from '../api/stock';
import { groupItems } from '../invoices/AddItemSheet';
import { formatPaise, parseScaled } from '../invoices/money';
import { strings } from '../strings';
import { colours, fonts, radii, spacing, type } from '../theme/tokens';
import { Body, Icon, Small } from '../ui';
import { MIN_TOUCH_TARGET } from '../ui/constants';
import { orderCategories } from './categoryOrder';
import { FoodMark } from './FoodMark';
import { ORDER_SEARCH_MIN, type OrderLayout } from './orderLayout';
import { tapSearch } from './tapSearch';

const s = strings.order.tap;
const POPULAR_KEY = '__popular__';
const CHIP_HEIGHT = 40;

function priceText(item: SellItem): string {
  return formatPaise(parseScaled(item.selling_price, 2) ?? 0);
}

/** Search + category list + item tiles. One tap on a tile adds one. In the `three` layout the
 * categories sit in a column on the left; in `two` and on a phone they are chips above the tiles. */
export function ItemTiles({
  items,
  popularIds,
  counts,
  onAdd,
  layout,
  groupOrder,
  tipVisible,
  onCloseTip,
}: {
  items: SellItem[];
  popularIds: number[];
  counts: Map<number, number>;
  onAdd: (item: SellItem) => void;
  layout: OrderLayout;
  /** The Owner's category order (names not listed go after, A to Z). */
  groupOrder: string[];
  tipVisible: boolean;
  onCloseTip: () => void;
}) {
  const active = useMemo(() => items.filter((item) => item.active !== false), [items]);
  const categories = useMemo(() => {
    const list = orderCategories(
      groupItems(active).map((c) => ({ key: c.key, title: c.title, items: c.items })),
      groupOrder,
    );
    const byId = new Map(active.map((item) => [item.id, item]));
    const top = popularIds.map((id) => byId.get(id)).filter((i): i is SellItem => Boolean(i));
    return top.length > 0 ? [{ key: POPULAR_KEY, title: s.popular, items: top }, ...list] : list;
  }, [active, popularIds, groupOrder]);

  // The order panel sits beside the items in `three` and `two`; the categories are a left column only in `three`.
  const wide = layout !== 'phone';
  const sideCats = layout === 'three';
  const [picked, setPicked] = useState<string | null>(null);
  const [query, setQuery] = useState('');
  const input = useRef<TextInput>(null);

  const selected = categories.find((c) => c.key === picked) ?? categories[0];
  const matches = useMemo(() => tapSearch(active, query), [active, query]);
  const searching = query.trim() !== '';
  const shown = searching ? matches : (selected?.items ?? []);
  const top = matches[0];

  useEffect(() => {
    if (wide) input.current?.focus();
  }, [wide]);

  function add(item: SellItem) {
    onAdd(item);
    if (wide) input.current?.focus();
  }

  function submit() {
    if (!top) return;
    onAdd(top);
    setQuery('');
    if (wide) input.current?.focus();
  }

  const hint = !searching ? s.enterIdle : top ? `${s.enterHint}: ${top.name}` : s.enterNone;

  const categoryList = (
    <View accessibilityLabel={s.categories} style={sideCats ? styles.sideList : styles.chipList}>
      {categories.map((c) => {
        const on = !searching && c.key === selected?.key;
        return (
          <Pressable
            key={c.key}
            accessibilityRole="button"
            accessibilityLabel={c.title}
            accessibilityState={{ selected: on }}
            onPress={() => {
              setPicked(c.key);
              setQuery('');
            }}
            style={[sideCats ? styles.sideItem : styles.chip, on ? styles.chipOn : null]}
          >
            <Small style={[styles.chipText, on ? styles.chipTextOn : null]} numberOfLines={1}>
              {c.title}
            </Small>
          </Pressable>
        );
      })}
    </View>
  );

  const searchBox = (
    <View style={styles.searchBox}>
      <View style={styles.searchRow}>
        <TextInput
          ref={input}
          accessibilityLabel={s.searchLabel}
          value={query}
          onChangeText={setQuery}
          onSubmitEditing={submit}
          blurOnSubmit={false}
          autoFocus={wide}
          placeholder={s.searchPlaceholder}
          placeholderTextColor={colours.muted}
          returnKeyType="done"
          autoCorrect={false}
          style={[styles.search, styles.flexInput, wide ? styles.searchMin : null]}
        />
      </View>
      <Small style={styles.muted}>{hint}</Small>
    </View>
  );

  const tiles = (
    <View style={styles.tilesBox}>
      {tipVisible ? (
        <View style={styles.tip}>
          <Small style={styles.tipText}>{s.tip}</Small>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={s.closeTip}
            onPress={onCloseTip}
            hitSlop={8}
            style={styles.tipClose}
          >
            <Icon name="close" size={18} colour={colours.muted} />
          </Pressable>
        </View>
      ) : null}
      {shown.length === 0 && !searching ? <Small style={styles.muted}>{s.noItems}</Small> : null}
      <View style={styles.grid}>
        {shown.map((item) => {
          const count = counts.get(item.id) ?? 0;
          return (
            <Pressable
              key={item.id}
              accessibilityRole="button"
              accessibilityLabel={s.add(item.name, priceText(item))}
              onPress={() => add(item)}
              style={[
                styles.tile,
                wide ? styles.tileWide : styles.tilePhone,
                count > 0 ? styles.tileOn : null,
              ]}
            >
              {item.short_code || item.food_type ? (
                <View style={styles.tileTop}>
                  <FoodMark type={item.food_type ?? ''} />
                  {item.short_code ? (
                    <Small style={styles.tileCode} numberOfLines={1}>
                      {item.short_code}
                    </Small>
                  ) : null}
                </View>
              ) : null}
              <Body style={styles.tileName} numberOfLines={2}>
                {item.name}
              </Body>
              <Small style={styles.tilePrice}>{priceText(item)}</Small>
              {count > 0 ? (
                <View style={styles.badge} accessibilityLabel={s.inOrder(count)}>
                  <Small style={styles.badgeText}>{count}</Small>
                </View>
              ) : null}
            </Pressable>
          );
        })}
      </View>
    </View>
  );

  if (sideCats) {
    return (
      <View style={styles.wideRow}>
        <ScrollView style={styles.sideScroll}>{categoryList}</ScrollView>
        <View style={styles.flex}>
          {searchBox}
          {tiles}
        </View>
      </View>
    );
  }
  return (
    <View style={styles.gap}>
      {searchBox}
      <ScrollView
        horizontal
        showsHorizontalScrollIndicator={false}
        style={styles.chipScroll}
        contentContainerStyle={styles.chipScrollContent}
      >
        {categoryList}
      </ScrollView>
      {tiles}
    </View>
  );
}

const styles = StyleSheet.create({
  flex: { flex: 1, minWidth: 0, gap: spacing.sm },
  gap: { gap: spacing.sm },
  searchBox: { gap: spacing.xs },
  searchRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  flexInput: { flex: 1, minWidth: 0 },
  searchMin: { minWidth: ORDER_SEARCH_MIN },
  tilesBox: { gap: spacing.sm },
  chipScroll: { flexGrow: 0, flexShrink: 0, height: CHIP_HEIGHT },
  chipScrollContent: { alignItems: 'flex-start' },
  muted: { color: colours.muted },
  wideRow: { flexDirection: 'row', gap: spacing.md, alignItems: 'flex-start' },
  sideScroll: { width: 160, maxHeight: 560, flexGrow: 0 },
  sideList: { gap: spacing.xs },
  chipList: { flexDirection: 'row', gap: spacing.sm },
  sideItem: {
    minHeight: MIN_TOUCH_TARGET,
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
    borderRadius: radii.sm,
    borderWidth: 2,
    borderColor: colours.mint,
    backgroundColor: colours.card,
  },
  chip: {
    height: CHIP_HEIGHT,
    maxWidth: 200,
    justifyContent: 'center',
    paddingHorizontal: 14,
    borderRadius: radii.pill,
    borderWidth: 2,
    borderColor: colours.mint,
    backgroundColor: colours.card,
  },
  chipOn: { backgroundColor: colours.primary, borderColor: colours.primary },
  chipText: { fontFamily: fonts.bodyExtraBold, color: colours.text },
  chipTextOn: { color: colours.card },
  search: {
    minHeight: 46,
    paddingHorizontal: spacing.md,
    borderRadius: radii.sm,
    borderWidth: 2,
    borderColor: colours.mint,
    backgroundColor: colours.card,
    color: colours.text,
    fontFamily: fonts.body,
    fontSize: type.md,
  },
  grid: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  tile: {
    minHeight: 96,
    justifyContent: 'space-between',
    padding: spacing.md,
    borderRadius: radii.md,
    borderWidth: 2,
    borderColor: colours.mint,
    backgroundColor: colours.card,
  },
  tilePhone: { flexBasis: '47%', flexGrow: 1, minHeight: 88 },
  tileWide: { flexBasis: 150, flexGrow: 1, maxWidth: 220 },
  tileOn: { borderColor: colours.primary, backgroundColor: colours.mint },
  tileName: { fontFamily: fonts.bodyExtraBold, color: colours.text, paddingRight: spacing.lg },
  tileTop: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  tileCode: { color: colours.muted, fontFamily: fonts.bodyBold, fontSize: type.xs },
  tip: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
    paddingLeft: spacing.md,
    borderRadius: radii.sm,
    backgroundColor: colours.mint,
  },
  tipText: { flex: 1, color: colours.text },
  tipClose: {
    width: MIN_TOUCH_TARGET,
    height: MIN_TOUCH_TARGET,
    alignItems: 'center',
    justifyContent: 'center',
  },
  tilePrice: { color: colours.muted },
  badge: {
    position: 'absolute',
    top: spacing.xs,
    right: spacing.xs,
    minWidth: 24,
    height: 24,
    paddingHorizontal: spacing.xs,
    alignItems: 'center',
    justifyContent: 'center',
    borderRadius: radii.pill,
    backgroundColor: colours.primary,
  },
  badgeText: { color: colours.card, fontFamily: fonts.bodyExtraBold },
});
