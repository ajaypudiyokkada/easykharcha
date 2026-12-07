import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Pressable, ScrollView, StyleSheet, TextInput, View } from 'react-native';

import type { SellItem } from '../api/stock';
import { groupItems } from '../invoices/AddItemSheet';
import { formatPaise, parseScaled } from '../invoices/money';
import { strings } from '../strings';
import { colours, fonts, radii, spacing, type } from '../theme/tokens';
import { Body, Button, Small } from '../ui';
import { MIN_TOUCH_TARGET } from '../ui/constants';
import { tapSearch } from './tapSearch';

const s = strings.order.tap;
const POPULAR_KEY = '__popular__';
const QUANTITIES = [1, 2, 3, 4, 5];

function priceText(item: SellItem): string {
  return formatPaise(parseScaled(item.selling_price, 2) ?? 0);
}

/** "Next tap adds" x1..x5 and Undo last. After one add the parent resets the quantity to x1. */
export function NextTapBar({
  value,
  onChange,
  canUndo,
  onUndo,
}: {
  value: number;
  onChange: (quantity: number) => void;
  canUndo: boolean;
  onUndo: () => void;
}) {
  return (
    <View style={styles.nextRow}>
      <Small style={styles.muted}>{s.nextTap}</Small>
      <View style={styles.qtyRow}>
        {QUANTITIES.map((q) => (
          <Pressable
            key={q}
            accessibilityRole="button"
            accessibilityLabel={`${s.nextTap} ${q}`}
            accessibilityState={{ selected: value === q }}
            onPress={() => onChange(q)}
            style={[styles.qtyBtn, value === q ? styles.qtyBtnOn : null]}
          >
            <Small style={[styles.qtyText, value === q ? styles.qtyTextOn : null]}>×{q}</Small>
          </Pressable>
        ))}
      </View>
      <Button label={s.undoLast} variant="link" onPress={onUndo} disabled={!canUndo} />
    </View>
  );
}

/** Search + category list + item tiles. One tap on a tile adds the "next tap" quantity. On wide
 * screens the categories sit in a column on the left; on a phone they are chips above two columns. */
export function ItemTiles({
  items,
  popularIds,
  counts,
  nextQty,
  onAdd,
  wide,
}: {
  items: SellItem[];
  popularIds: number[];
  counts: Map<number, number>;
  nextQty: number;
  onAdd: (item: SellItem) => void;
  wide: boolean;
}) {
  const active = useMemo(() => items.filter((item) => item.active !== false), [items]);
  const categories = useMemo(() => {
    const list = groupItems(active).map((c) => ({ key: c.key, title: c.title, items: c.items }));
    const byId = new Map(active.map((item) => [item.id, item]));
    const top = popularIds.map((id) => byId.get(id)).filter((i): i is SellItem => Boolean(i));
    return top.length > 0 ? [{ key: POPULAR_KEY, title: s.popular, items: top }, ...list] : list;
  }, [active, popularIds]);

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

  const hint = !searching
    ? s.enterIdle
    : top
      ? `${s.enterHint}: ${top.name} × ${nextQty}`
      : s.enterNone;

  const categoryList = (
    <View accessibilityLabel={s.categories} style={wide ? styles.sideList : styles.chipList}>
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
            style={[wide ? styles.sideItem : styles.chip, on ? styles.chipOn : null]}
          >
            <Small style={[styles.chipText, on ? styles.chipTextOn : null]} numberOfLines={1}>
              {c.title}
            </Small>
          </Pressable>
        );
      })}
    </View>
  );

  const grid = (
    <View style={styles.flex}>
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
        style={styles.search}
      />
      <Small style={styles.muted}>{hint}</Small>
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

  if (wide) {
    return (
      <View style={styles.wideRow}>
        <ScrollView style={styles.sideScroll}>{categoryList}</ScrollView>
        {grid}
      </View>
    );
  }
  return (
    <View style={styles.gap}>
      <ScrollView horizontal showsHorizontalScrollIndicator={false}>
        {categoryList}
      </ScrollView>
      {grid}
    </View>
  );
}

const styles = StyleSheet.create({
  flex: { flex: 1, minWidth: 0, gap: spacing.sm },
  gap: { gap: spacing.sm },
  muted: { color: colours.muted },
  nextRow: { flexDirection: 'row', alignItems: 'center', flexWrap: 'wrap', gap: spacing.sm },
  qtyRow: { flexDirection: 'row', gap: spacing.xs },
  qtyBtn: {
    minWidth: MIN_TOUCH_TARGET,
    minHeight: MIN_TOUCH_TARGET,
    alignItems: 'center',
    justifyContent: 'center',
    borderRadius: radii.sm,
    borderWidth: 2,
    borderColor: colours.mint,
    backgroundColor: colours.card,
  },
  qtyBtnOn: { backgroundColor: colours.primary, borderColor: colours.primary },
  qtyText: { fontFamily: fonts.bodyExtraBold, color: colours.text },
  qtyTextOn: { color: colours.card },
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
    minHeight: MIN_TOUCH_TARGET,
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
    borderRadius: radii.pill,
    borderWidth: 2,
    borderColor: colours.mint,
    backgroundColor: colours.card,
  },
  chipOn: { backgroundColor: colours.primary, borderColor: colours.primary },
  chipText: { fontFamily: fonts.bodyExtraBold, color: colours.text },
  chipTextOn: { color: colours.card },
  search: {
    minHeight: MIN_TOUCH_TARGET,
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
  tilePhone: { flexBasis: '48%', flexGrow: 1 },
  tileWide: { flexBasis: 150, flexGrow: 1, maxWidth: 220 },
  tileOn: { borderColor: colours.primary, backgroundColor: colours.mint },
  tileName: { fontFamily: fonts.bodyExtraBold, color: colours.text, paddingRight: spacing.lg },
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
