import React, { useCallback, useMemo, useState } from 'react';
import { FlatList, Modal, Pressable, StyleSheet, TextInput, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import type { SellItem } from '../api/stock';
import { useMinWidth } from '../hooks/useMinWidth';
import { strings } from '../strings';
import { colours, fonts, radii, spacing, type } from '../theme/tokens';
import { Body, Button, Heading, Icon, Small, TextField } from '../ui';
import { BREAKPOINT_TABLET, MIN_TOUCH_TARGET } from '../ui/constants';
import { formatPaise, parseScaled } from './money';
import type { InvoiceLineDraft } from './draft';

const s = strings.invoice.addSheet;
const MAX_RESULTS = 30;

type Props = {
  visible: boolean;
  onClose: () => void;
  items: SellItem[];
  loaded: boolean;
  lines: InvoiceLineDraft[];
  /** The bill's own total (its tax and rounding rules), in paise. */
  totalPaise: number;
  onAdd: (item: SellItem, quantity: number) => void;
  onSetQuantity: (item: SellItem, quantity: number) => void;
  onRemove: (item: SellItem) => void;
};

type Category = { key: string; title: string; items: SellItem[] };

type Row =
  | { kind: 'header'; key: string; category: Category; open: boolean; added: number }
  | { kind: 'dish'; key: string; item: SellItem; category: string; query: string };

/** Groups dishes by their menu group ("Other" last); with no groups at all, by first letter. */
export function groupItems(items: SellItem[]): Category[] {
  const hasGroups = items.some((item) => item.group.trim() !== '');
  const name = (item: SellItem) =>
    hasGroups
      ? item.group.trim() || s.other
      : (item.name.trim().charAt(0).toUpperCase() || '#').replace(/[^A-Z0-9]/, '#');
  const map = new Map<string, SellItem[]>();
  for (const item of items) {
    const key = name(item);
    map.set(key, [...(map.get(key) ?? []), item]);
  }
  return [...map.entries()]
    .sort(([a], [b]) => (a === s.other ? 1 : b === s.other ? -1 : a.localeCompare(b)))
    .map(([title, list]) => ({
      key: title,
      title,
      items: [...list].sort((a, b) => a.name.localeCompare(b.name)),
    }));
}

function editDistance(a: string, b: string): number {
  const row = Array.from({ length: b.length + 1 }, (_, i) => i);
  for (let i = 1; i <= a.length; i += 1) {
    let prev = row[0];
    row[0] = i;
    for (let j = 1; j <= b.length; j += 1) {
      const next = row[j];
      row[j] = Math.min(row[j] + 1, row[j - 1] + 1, prev + (a[i - 1] === b[j - 1] ? 0 : 1));
      prev = next;
    }
  }
  return row[b.length];
}

/** 0 = starts with the text, 1 = contains it, 2 = a word is a small typo away, null = no match. */
export function searchRank(name: string, query: string): number | null {
  const n = name.toLowerCase();
  const q = query.trim().toLowerCase();
  if (!q) return null;
  if (n.startsWith(q)) return 0;
  if (n.includes(q)) return 1;
  if (q.length < 3) return null;
  const allowed = q.length > 6 ? 2 : 1;
  const hit = n
    .split(/[^a-z0-9]+/)
    .some((word) => word && editDistance(word.slice(0, q.length + 1), q) <= allowed);
  return hit ? 2 : null;
}

function Highlighted({ text, query }: { text: string; query: string }) {
  const q = query.trim().toLowerCase();
  const at = q ? text.toLowerCase().indexOf(q) : -1;
  if (at < 0) return <Body style={styles.dishName}>{text}</Body>;
  return (
    <Body style={styles.dishName}>
      {text.slice(0, at)}
      <Body style={styles.mark}>{text.slice(at, at + q.length)}</Body>
      {text.slice(at + q.length)}
    </Body>
  );
}

/** Add item on Create invoice: categories collapsed (an accordion), a search that only shows dishes
 * once something is typed, a stepper that starts at 0, "Add to Invoice", and Modify / Remove for what
 * is already on the bill. The list is virtualised, so a long menu stays smooth; the sheet stays open
 * while adding and a sticky footer shows the bill's own total. */
export function AddItemSheet({
  visible,
  onClose,
  items,
  loaded,
  lines,
  totalPaise,
  onAdd,
  onSetQuantity,
  onRemove,
}: Props) {
  const insets = useSafeAreaInsets();
  const isWide = useMinWidth(BREAKPOINT_TABLET);
  const [query, setQuery] = useState('');
  const [open, setOpen] = useState<Record<string, boolean>>({});

  const categories = useMemo(() => groupItems(items), [items]);
  const onBill = useMemo(
    () => new Map(lines.map((l) => [l.sellItemId, parseScaled(l.quantity, 0) ?? 0])),
    [lines],
  );
  const categoryOf = useMemo(() => {
    const map = new Map<number, string>();
    for (const category of categories)
      for (const item of category.items) map.set(item.id, category.title);
    return map;
  }, [categories]);

  const searching = query.trim() !== '';
  const rows = useMemo<Row[]>(() => {
    if (searching) {
      const ranked = items
        .map((item) => ({ item, rank: searchRank(item.name, query) }))
        .filter((r): r is { item: SellItem; rank: number } => r.rank !== null)
        .sort((a, b) => a.rank - b.rank || a.item.name.localeCompare(b.item.name))
        .slice(0, MAX_RESULTS + 1);
      return ranked.slice(0, MAX_RESULTS).map(({ item }) => ({
        kind: 'dish' as const,
        key: `d${item.id}`,
        item,
        category: categoryOf.get(item.id) ?? '',
        query,
      }));
    }
    const out: Row[] = [];
    for (const category of categories) {
      const isOpen = Boolean(open[category.key]);
      out.push({
        kind: 'header',
        key: `h${category.key}`,
        category,
        open: isOpen,
        added: category.items.filter((i) => onBill.has(i.id)).length,
      });
      if (isOpen) {
        for (const item of category.items) {
          out.push({ kind: 'dish', key: `d${item.id}`, item, category: category.title, query: '' });
        }
      }
    }
    return out;
  }, [searching, query, items, categories, open, onBill, categoryOf]);

  const matchCount = searching
    ? items.filter((item) => searchRank(item.name, query) !== null).length
    : 0;

  const toggle = useCallback((key: string) => setOpen((cur) => ({ ...cur, [key]: !cur[key] })), []);
  const close = () => {
    setQuery('');
    onClose();
  };

  const renderItem = useCallback(
    ({ item: row }: { item: Row }) =>
      row.kind === 'header' ? (
        <Pressable
          accessibilityRole="button"
          accessibilityState={{ expanded: row.open }}
          accessibilityLabel={s.categoryHeader(
            row.category.title,
            row.category.items.length,
            row.added,
          )}
          onPress={() => toggle(row.category.key)}
          style={styles.header}
        >
          <Body style={styles.headerText}>
            {s.categoryHeader(row.category.title, row.category.items.length, row.added)}
          </Body>
          <Icon name={row.open ? 'chevronDown' : 'chevronRight'} size={20} colour={colours.muted} />
        </Pressable>
      ) : (
        <DishRow
          item={row.item}
          category={row.query ? row.category : ''}
          query={row.query}
          onBill={onBill.get(row.item.id)}
          onAdd={onAdd}
          onSetQuantity={onSetQuantity}
          onRemove={onRemove}
        />
      ),
    [onBill, onAdd, onSetQuantity, onRemove, toggle],
  );

  return (
    <Modal visible={visible} transparent animationType="fade" onRequestClose={close}>
      <Pressable
        style={[styles.overlay, isWide ? styles.overlayCentred : styles.overlayBottom]}
        onPress={close}
      >
        <Pressable
          style={[
            styles.panel,
            isWide ? styles.dialog : styles.sheet,
            { paddingBottom: spacing.md + (isWide ? 0 : insets.bottom) },
          ]}
          onPress={(event) => event.stopPropagation()}
        >
          <View style={styles.head}>
            <Heading level={3}>{s.title}</Heading>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel="Close"
              onPress={close}
              style={styles.closeBtn}
            >
              <Icon name="close" size={20} colour={colours.text} />
            </Pressable>
          </View>

          {loaded && items.length === 0 ? (
            <Body>{s.noItems}</Body>
          ) : (
            <>
              <TextField
                label={s.search}
                value={query}
                onChangeText={setQuery}
                clearable
                clearLabel={s.clearSearch}
              />
              <FlatList
                data={rows}
                keyExtractor={(row) => row.key}
                renderItem={renderItem}
                style={styles.list}
                contentContainerStyle={styles.listContent}
                keyboardShouldPersistTaps="handled"
                initialNumToRender={12}
                maxToRenderPerBatch={10}
                windowSize={7}
                removeClippedSubviews
                ListEmptyComponent={
                  searching && loaded ? (
                    <View style={styles.noMatchBox}>
                      <Small style={styles.muted}>{s.noMatch}</Small>
                      <Pressable
                        accessibilityRole="button"
                        accessibilityLabel={s.clearSearch}
                        style={styles.clearAction}
                        onPress={() => setQuery('')}
                      >
                        <Small style={styles.clearActionText}>{s.clearSearch}</Small>
                      </Pressable>
                    </View>
                  ) : null
                }
                ListFooterComponent={
                  searching && matchCount > MAX_RESULTS ? (
                    <Small style={styles.muted}>{s.keepTyping}</Small>
                  ) : null
                }
              />
            </>
          )}

          <View style={styles.footer}>
            <Body style={styles.footerText}>
              {s.footerTotal(lines.length, formatPaise(totalPaise))}
            </Body>
            <View style={styles.footerButton}>
              <Button label={s.done} variant="primary" onPress={close} />
            </View>
          </View>
        </Pressable>
      </Pressable>
    </Modal>
  );
}

type DishProps = {
  item: SellItem;
  /** Shown in small text under the name (while searching). */
  category: string;
  query: string;
  onBill: number | undefined;
  onAdd: (item: SellItem, quantity: number) => void;
  onSetQuantity: (item: SellItem, quantity: number) => void;
  onRemove: (item: SellItem) => void;
};

const DishRow = React.memo(function DishRow({
  item,
  category,
  query,
  onBill,
  onAdd,
  onSetQuantity,
  onRemove,
}: DishProps) {
  const [quantity, setQuantity] = useState('0');
  const [modifying, setModifying] = useState(false);
  const parsed = parseScaled(quantity, 0) ?? 0;

  function change(delta: number) {
    setQuantity(String(Math.max(modifying ? 1 : 0, parsed + delta)));
  }

  const stepper = (
    <View style={styles.controls}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={strings.invoice.decrease}
        onPress={() => change(-1)}
        style={styles.miniStep}
      >
        <Icon name="minus" size={18} colour={colours.primary} />
      </Pressable>
      <TextInput
        accessibilityLabel={s.quantity(item.name)}
        value={quantity}
        onChangeText={(text) => setQuantity(text.replace(/[^0-9]/g, ''))}
        keyboardType="number-pad"
        maxLength={6}
        style={styles.miniQty}
      />
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={strings.invoice.increase}
        onPress={() => change(1)}
        style={styles.miniStep}
      >
        <Icon name="plus" size={18} colour={colours.primary} />
      </Pressable>
    </View>
  );

  return (
    <View style={styles.dish}>
      <View style={styles.dishTop}>
        <View style={styles.flex}>
          <Highlighted text={item.name} query={query} />
          {category ? <Small style={styles.muted}>{category}</Small> : null}
        </View>
        <Body style={styles.dishName}>{formatPaise(parseScaled(item.selling_price, 2) ?? 0)}</Body>
      </View>

      {onBill !== undefined && !modifying ? (
        <View style={styles.controls}>
          <Small style={[styles.flex, styles.onBill]}>{s.qtyOnBill(onBill)}</Small>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={`${s.modify} ${item.name}`}
            onPress={() => {
              setQuantity(String(onBill));
              setModifying(true);
            }}
            style={styles.secondaryBtn}
          >
            <Body style={styles.secondaryText}>{s.modify}</Body>
          </Pressable>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={`${s.remove} ${item.name}`}
            onPress={() => onRemove(item)}
            style={styles.secondaryBtn}
          >
            <Body style={styles.removeText}>{s.remove}</Body>
          </Pressable>
        </View>
      ) : onBill !== undefined ? (
        <View style={styles.controls}>
          {stepper}
          <View style={styles.flex} />
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={`${s.update} ${item.name}`}
            accessibilityState={{ disabled: parsed < 1 }}
            disabled={parsed < 1}
            onPress={() => {
              onSetQuantity(item, parsed);
              setModifying(false);
              setQuantity('0');
            }}
            style={[styles.addBtn, parsed < 1 ? styles.addBtnDisabled : null]}
          >
            <Body style={styles.addBtnText}>{s.update}</Body>
          </Pressable>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={`${s.cancel} ${item.name}`}
            onPress={() => {
              setModifying(false);
              setQuantity('0');
            }}
            style={styles.secondaryBtn}
          >
            <Body style={styles.secondaryText}>{s.cancel}</Body>
          </Pressable>
        </View>
      ) : (
        <View style={styles.controls}>
          {stepper}
          <View style={styles.flex} />
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={`${s.addToInvoice} ${item.name}`}
            accessibilityState={{ disabled: parsed < 1 }}
            disabled={parsed < 1}
            onPress={() => {
              onAdd(item, parsed);
              setQuantity('0');
            }}
            style={[styles.addBtn, parsed < 1 ? styles.addBtnDisabled : null]}
          >
            <Body style={styles.addBtnText}>{s.addToInvoice}</Body>
          </Pressable>
        </View>
      )}
    </View>
  );
});

const styles = StyleSheet.create({
  overlay: { flex: 1, backgroundColor: 'rgba(34,49,46,0.35)' },
  overlayBottom: { justifyContent: 'flex-end' },
  overlayCentred: { justifyContent: 'center', alignItems: 'center', padding: spacing.xl },
  panel: { backgroundColor: colours.card, height: '90%', gap: spacing.sm },
  sheet: {
    borderTopLeftRadius: radii.lg,
    borderTopRightRadius: radii.lg,
    paddingHorizontal: spacing.md,
    paddingTop: spacing.md,
  },
  dialog: {
    width: '100%',
    maxWidth: 520,
    maxHeight: '90%',
    borderRadius: radii.lg,
    padding: spacing.lg,
  },
  head: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.md,
  },
  closeBtn: {
    width: MIN_TOUCH_TARGET,
    height: MIN_TOUCH_TARGET,
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
    alignItems: 'center',
    justifyContent: 'center',
  },
  list: { flex: 1 },
  listContent: { gap: spacing.sm, paddingBottom: spacing.sm },
  flex: { flex: 1, minWidth: 0 },
  muted: { color: colours.muted },
  noMatchBox: { gap: spacing.xs, alignItems: 'flex-start' },
  clearAction: { minHeight: 44, justifyContent: 'center' },
  clearActionText: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  header: {
    minHeight: 52,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
    paddingHorizontal: spacing.md,
    borderRadius: radii.md,
    backgroundColor: colours.mint,
  },
  headerText: { fontFamily: fonts.bodyExtraBold, flex: 1 },
  dish: {
    gap: spacing.xs,
    padding: spacing.sm,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    backgroundColor: colours.card,
  },
  dishTop: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  dishName: { fontFamily: fonts.bodyExtraBold },
  mark: { fontFamily: fonts.bodyExtraBold, backgroundColor: colours.mint, color: colours.primary },
  controls: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, minHeight: 48 },
  onBill: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  miniStep: {
    width: 44,
    height: 44,
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
    alignItems: 'center',
    justifyContent: 'center',
  },
  miniQty: {
    width: 56,
    height: 44,
    textAlign: 'center',
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    color: colours.text,
    fontFamily: fonts.bodyExtraBold,
    fontSize: type.md,
    backgroundColor: colours.card,
  },
  addBtn: {
    minHeight: 44,
    paddingHorizontal: spacing.md,
    borderRadius: radii.pill,
    backgroundColor: colours.primary,
    alignItems: 'center',
    justifyContent: 'center',
  },
  addBtnDisabled: { opacity: 0.4 },
  addBtnText: { color: colours.card, fontFamily: fonts.bodyExtraBold },
  secondaryBtn: {
    minHeight: 44,
    paddingHorizontal: spacing.md,
    borderRadius: radii.pill,
    borderWidth: 2,
    borderColor: colours.mint,
    alignItems: 'center',
    justifyContent: 'center',
  },
  secondaryText: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  removeText: { color: colours.danger, fontFamily: fonts.bodyExtraBold },
  footer: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
    paddingTop: spacing.sm,
    borderTopWidth: 2,
    borderTopColor: colours.mint,
  },
  footerText: { flex: 1, fontFamily: fonts.bodyExtraBold },
  footerButton: { minWidth: 110 },
});
