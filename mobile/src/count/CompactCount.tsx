import React, { useEffect, useMemo, useState } from 'react';
import { Platform, Pressable, StyleSheet, TextInput, View } from 'react-native';

import type { CountFormItem } from '../api/counts';
import { defaultEntryUnit } from '../forms/QuantityInput';
import { formatIndianNumber } from '../format';
import { useMinWidth } from '../hooks/useMinWidth';
import { isChanged, prefillNote } from './prefill';
import { strings } from '../strings';
import { colours, fonts, radii, spacing, type as typeScale } from '../theme/tokens';
import { Icon, Small, TextField } from '../ui';
import { MIN_TOUCH_TARGET } from '../ui/constants';
import { displayQuantity, pluralUnit, unitFor } from '../units';

const s = strings.count;

/** What the person typed for one item. Blank = not counted (it is skipped when saving). */
export type CompactLine = {
  countedQty: string;
  entryUnit: string | null;
  /** A moved row the person confirmed as it stands: counted, not "not recounted". */
  confirmed?: boolean;
};

/** From this window width the rows run in two columns. */
const TWO_COLUMNS_FROM = 1024;

type Props = {
  items: CountFormItem[];
  lines: Record<number, CompactLine>;
  onChange: (itemId: number, patch: Partial<CompactLine>) => void;
  /** Opening count started from the last closing count: offers "Clear all" and "Show only changed". */
  onClearAll?: () => void;
  /** Scrolls to (and highlights) this item's row once the list is on screen. */
  focusItemId?: number | null;
};

function groupName(item: CountFormItem): string {
  return item.group?.trim() || s.ungrouped;
}

/** The one count layout (starting stock, opening, closing): a compact row per item — name, a number
 * with – / + and the item's unit — grouped by stock category, with a search box and a "show only not
 * counted" toggle. Blank rows are skipped. A pack toggle on the row switches packs / units. */
export function CompactCount({ items, lines, onChange, onClearAll, focusItemId }: Props) {
  const twoColumns = useMinWidth(TWO_COLUMNS_FROM);
  const [query, setQuery] = useState('');
  // Rows counted when the toggle was switched on stay out of the list; a row you are typing in does
  // not vanish under your fingers.
  const [hideCounted, setHideCounted] = useState<Set<number> | null>(null);
  // "Show only changed" works the same way: the rows changed when it was switched on.
  const [onlyChanged, setOnlyChanged] = useState<Set<number> | null>(null);
  const prefilled = items.some((item) => item.prefill_qty != null);

  const groups = useMemo(() => {
    const needle = query.trim().toLowerCase();
    const map = new Map<string, CountFormItem[]>();
    for (const item of items) {
      if (needle && !item.name.toLowerCase().includes(needle)) continue;
      if (hideCounted?.has(item.id)) continue;
      if (onlyChanged && !onlyChanged.has(item.id)) continue;
      const key = groupName(item);
      map.set(key, [...(map.get(key) ?? []), item]);
    }
    return [...map.entries()].sort(([a], [b]) => {
      if (a === s.ungrouped) return 1;
      if (b === s.ungrouped) return -1;
      return a.localeCompare(b);
    });
  }, [items, query, hideCounted, onlyChanged]);

  useEffect(() => {
    if (focusItemId == null || Platform.OS !== 'web' || items.length === 0) return;
    const timer = setTimeout(() => {
      document
        .getElementById(`count-row-${focusItemId}`)
        ?.scrollIntoView({ block: 'center', behavior: 'smooth' });
    }, 100);
    return () => clearTimeout(timer);
  }, [focusItemId, items.length]);

  function toggleOnlyNotCounted() {
    if (hideCounted) {
      setHideCounted(null);
      return;
    }
    setHideCounted(
      new Set(items.filter((i) => (lines[i.id]?.countedQty ?? '').trim() !== '').map((i) => i.id)),
    );
  }

  function toggleOnlyChanged() {
    if (onlyChanged) {
      setOnlyChanged(null);
      return;
    }
    setOnlyChanged(
      new Set(items.filter((i) => isChanged(i, lines[i.id]?.countedQty ?? '')).map((i) => i.id)),
    );
  }

  return (
    <View style={styles.wrap}>
      <View style={twoColumns ? styles.toolsWide : styles.tools}>
        <View style={twoColumns ? styles.searchWide : styles.search}>
          <TextField
            label={s.searchLabel}
            value={query}
            onChangeText={setQuery}
            placeholder={s.searchPlaceholder}
          />
        </View>
        <Pressable
          accessibilityRole="checkbox"
          accessibilityState={{ checked: hideCounted !== null }}
          onPress={toggleOnlyNotCounted}
          style={styles.toggle}
        >
          <View style={[styles.box, hideCounted ? styles.boxOn : null]}>
            {hideCounted ? <Icon name="success" size={14} colour={colours.card} /> : null}
          </View>
          <Small style={styles.toggleText}>{s.onlyNotCounted}</Small>
        </Pressable>
        {prefilled ? (
          <Pressable
            accessibilityRole="checkbox"
            accessibilityState={{ checked: onlyChanged !== null }}
            onPress={toggleOnlyChanged}
            style={styles.toggle}
          >
            <View style={[styles.box, onlyChanged ? styles.boxOn : null]}>
              {onlyChanged ? <Icon name="success" size={14} colour={colours.card} /> : null}
            </View>
            <Small style={styles.toggleText}>{s.onlyChanged}</Small>
          </Pressable>
        ) : null}
        {prefilled && onClearAll ? (
          <Pressable accessibilityRole="button" onPress={onClearAll} style={styles.toggle}>
            <Small style={styles.clearAll}>{s.clearAll}</Small>
          </Pressable>
        ) : null}
      </View>

      {groups.length === 0 ? <Small style={styles.muted}>{s.nothingToShow}</Small> : null}
      {groups.map(([name, rows]) => (
        <View key={name} style={styles.group}>
          <Small style={styles.groupTitle}>{name}</Small>
          <View style={styles.rows}>
            {rows.map((item) => (
              <View key={item.id} style={twoColumns ? styles.cellTwo : styles.cellOne}>
                <CountRow
                  item={item}
                  line={lines[item.id] ?? { countedQty: '', entryUnit: null }}
                  onChange={(patch) => onChange(item.id, patch)}
                  focused={item.id === focusItemId}
                />
              </View>
            ))}
          </View>
        </View>
      ))}
    </View>
  );
}

/** "last: 48 cans", "1 can", "1.5 kg": the stock unit, rolled up, in its plural unless it is 1. */
function lastText(quantity: string, unit: string): string {
  const [value, shown] = displayQuantity(Number(quantity), unit);
  return `${formatIndianNumber(value)} ${unitFor(shown, value)}`;
}

export function CountRow({
  item,
  line,
  onChange,
  focused,
  reason,
  grey,
}: {
  item: CountFormItem;
  line: CompactLine;
  onChange: (patch: Partial<CompactLine>) => void;
  focused?: boolean;
  /** C3: why this row is on the list ("Sold 14 plates"). */
  reason?: string | null;
  /** The value is the carried-forward one, untouched: shown grey. */
  grey?: boolean;
}) {
  const ownUnit = defaultEntryUnit(item);
  const packName = item.pack_size_base_qty && item.pack_name ? item.pack_name : null;
  const unit = line.entryUnit || ownUnit;
  const counted = line.countedQty.trim() !== '';

  function step(delta: number) {
    const next = Math.max(0, (parseFloat(line.countedQty) || 0) + delta);
    onChange({ countedQty: String(next) });
  }

  return (
    <View
      nativeID={`count-row-${item.id}`}
      style={[styles.row, counted ? styles.rowCounted : null, focused ? styles.rowFocused : null]}
    >
      <View style={styles.nameCol}>
        <Small style={styles.name}>{item.name}</Small>
        {reason ? <Small style={styles.reason}>{reason}</Small> : null}
        {item.last_qty ? (
          <Small style={styles.muted}>{s.lastCount(lastText(item.last_qty, item.unit))}</Small>
        ) : null}
        {prefillNote(item, s.prefillWastage) ? (
          <Small style={styles.muted}>{prefillNote(item, s.prefillWastage)}</Small>
        ) : null}
        {/* A pack that is the item's own unit ("packs" / "packs") is one choice: no toggle. */}
        {packName && packName !== ownUnit ? (
          <View style={styles.packToggle}>
            {[packName, ownUnit].map((choice) => {
              const on = unit === choice;
              return (
                <Pressable
                  key={choice}
                  accessibilityRole="radio"
                  accessibilityState={{ checked: on }}
                  accessibilityLabel={`${item.name}: ${pluralUnit(choice)}`}
                  onPress={() => onChange({ entryUnit: choice })}
                  style={[styles.packChip, on ? styles.packChipOn : null]}
                >
                  <Small style={on ? styles.packTextOn : styles.packText}>
                    {pluralUnit(choice)}
                  </Small>
                </Pressable>
              );
            })}
          </View>
        ) : null}
      </View>
      <View style={styles.entry}>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={s.decrease(item.name)}
          onPress={() => step(-1)}
          style={styles.stepBtn}
        >
          <Icon name="minus" size={16} colour={colours.text} />
        </Pressable>
        <TextInput
          accessibilityLabel={s.quantityLabel(item.name)}
          value={line.countedQty}
          onChangeText={(text) => onChange({ countedQty: text, confirmed: false })}
          keyboardType="decimal-pad"
          placeholder="–"
          placeholderTextColor={colours.muted}
          style={[styles.input, grey ? styles.inputGrey : null]}
        />
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={s.increase(item.name)}
          onPress={() => step(1)}
          style={styles.stepBtn}
        >
          <Icon name="plus" size={16} colour={colours.text} />
        </Pressable>
        <Small style={styles.unit} numberOfLines={1}>
          {pluralUnit(unit)}
        </Small>
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { gap: spacing.md },
  reason: { color: colours.primary, fontFamily: fonts.bodyBold },
  inputGrey: { color: colours.muted },
  tools: { gap: spacing.sm },
  toolsWide: { flexDirection: 'row', alignItems: 'flex-end', gap: spacing.lg },
  search: { minWidth: 0 },
  searchWide: { flex: 1, minWidth: 0 },
  toggle: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    minHeight: MIN_TOUCH_TARGET,
  },
  box: {
    width: 22,
    height: 22,
    borderRadius: 6,
    borderWidth: 2,
    borderColor: colours.primary,
    alignItems: 'center',
    justifyContent: 'center',
  },
  boxOn: { backgroundColor: colours.primary },
  toggleText: { fontFamily: fonts.bodyExtraBold },
  muted: { color: colours.muted },
  clearAll: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  group: { gap: spacing.sm },
  groupTitle: {
    color: colours.muted,
    fontFamily: fonts.bodyExtraBold,
    textTransform: 'uppercase',
    letterSpacing: 0.5,
  },
  rows: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    justifyContent: 'space-between',
    rowGap: spacing.sm,
  },
  cellOne: { width: '100%' },
  cellTwo: { width: '49%', minWidth: 0 },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    paddingVertical: spacing.sm,
    paddingHorizontal: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    backgroundColor: colours.card,
  },
  rowCounted: { borderColor: colours.primary },
  rowFocused: { borderColor: colours.warning, borderWidth: 3 },
  nameCol: { flex: 1, minWidth: 0, gap: 2 },
  name: { fontFamily: fonts.bodyExtraBold, fontSize: typeScale.sm, color: colours.text },
  packToggle: { flexDirection: 'row', gap: spacing.xs, marginTop: 2 },
  packChip: {
    minHeight: 28,
    paddingHorizontal: spacing.sm,
    justifyContent: 'center',
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
  },
  packChipOn: { backgroundColor: colours.primary },
  packText: { color: colours.text, fontFamily: fonts.bodyExtraBold },
  packTextOn: { color: colours.card, fontFamily: fonts.bodyExtraBold },
  entry: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  stepBtn: {
    width: 40,
    height: 40,
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
    alignItems: 'center',
    justifyContent: 'center',
  },
  input: {
    width: 56,
    height: 40,
    textAlign: 'center',
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.sm,
    backgroundColor: colours.card,
    color: colours.text,
    fontFamily: fonts.bodyBold,
    fontSize: typeScale.md,
    paddingHorizontal: spacing.xs,
  },
  unit: { width: 58, color: colours.muted, fontFamily: fonts.bodyExtraBold },
});
