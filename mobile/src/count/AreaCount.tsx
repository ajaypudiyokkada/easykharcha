import React, { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import type { CountFormItem } from '../api/counts';
import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Small } from '../ui';
import { MIN_TOUCH_TARGET } from '../ui/constants';
import { type AreaGroup, countedAndKept, isDone, isMoved } from './areas';
import { CompactLine, CountRow } from './CompactCount';
import { isSameAsBefore } from './prefill';

const s = strings.count;

type Props = {
  groups: AreaGroup[];
  areaIndex: number;
  onAreaIndex: (index: number) => void;
  lines: Record<number, CompactLine>;
  onChange: (itemId: number, patch: Partial<CompactLine>) => void;
  focusItemId?: number | null;
};

const lineOf = (lines: Record<number, CompactLine>, item: CountFormItem): CompactLine =>
  lines[item.id] ?? { countedQty: '', entryUnit: null };

/** C2/C3 the count walks the shelves: chips jump between them ("Freezer 4/5"), and each shelf is one
 * card: what moved first (with why), everything that is the same as before folded under "Show". */
export function AreaCount({ groups, areaIndex, onAreaIndex, lines, onChange, focusItemId }: Props) {
  const [showSame, setShowSame] = useState<Record<string, boolean>>({});
  const group = groups[Math.min(areaIndex, groups.length - 1)];
  if (!group) return null;
  const key = group.name;
  const moved = group.items.filter(isMoved);
  const same = group.items.filter((item) => !isMoved(item));
  const done = group.items.filter((item) => isDone(item, lines[item.id])).length;
  const tally = countedAndKept(group.items, lines);

  function row(item: CountFormItem, withConfirm: boolean) {
    const line = lineOf(lines, item);
    const untouched = isSameAsBefore(item, line.countedQty);
    return (
      <View key={item.id}>
        <CountRow
          item={item}
          line={line}
          onChange={(patch) => onChange(item.id, patch)}
          focused={item.id === focusItemId}
          reason={item.moved?.reason ?? null}
          grey={untouched && !line.confirmed}
        />
        {withConfirm && item.prefill_qty != null && untouched ? (
          <Pressable
            accessibilityRole="button"
            accessibilityState={{ selected: !!line.confirmed }}
            accessibilityLabel={`${item.name}: ${s.sameConfirm}`}
            onPress={() => onChange(item.id, { confirmed: !line.confirmed })}
            style={[styles.confirm, line.confirmed ? styles.confirmOn : null]}
          >
            <Small style={line.confirmed ? styles.confirmTextOn : styles.confirmText}>
              {line.confirmed ? s.sameConfirmed : s.sameConfirm}
            </Small>
          </Pressable>
        ) : null}
      </View>
    );
  }

  return (
    <View style={styles.wrap}>
      <View style={styles.chips}>
        {groups.map((g, index) => {
          const n = g.items.filter((item) => isDone(item, lines[item.id])).length;
          const on = index === areaIndex;
          return (
            <Pressable
              key={g.name}
              accessibilityRole="button"
              accessibilityState={{ selected: on }}
              onPress={() => onAreaIndex(index)}
              style={[styles.chip, on ? styles.chipOn : null]}
            >
              <Small style={[styles.chipText, on ? styles.chipTextOn : null]}>
                {s.areaChip(g.name, n, g.items.length)}
              </Small>
            </Pressable>
          );
        })}
      </View>

      <View style={styles.card}>
        <View style={styles.cardHead}>
          <Small style={styles.cardTitle}>{group.name}</Small>
          <Small style={styles.muted}>
            {tally.kept > 0
              ? s.areaProgressKept(tally.counted, tally.kept, group.items.length)
              : s.areaProgress(done, group.items.length)}
          </Small>
        </View>
        {moved.length > 0 ? (
          <>
            <Small style={styles.muted}>{s.movedTitle}</Small>
            {moved.map((item) => row(item, true))}
          </>
        ) : null}
        {same.length > 0 ? (
          <>
            <Pressable
              accessibilityRole="button"
              accessibilityState={{ expanded: !!showSame[key] }}
              onPress={() => setShowSame((current) => ({ ...current, [key]: !current[key] }))}
              style={styles.sameHead}
            >
              <Small style={styles.cardTitle}>{s.sameGroup(same.length)}</Small>
              <Small style={styles.link}>{showSame[key] ? s.hide : s.show}</Small>
            </Pressable>
            {showSame[key] ? same.map((item) => row(item, false)) : null}
          </>
        ) : null}
      </View>
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { gap: spacing.md },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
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
  card: {
    gap: spacing.sm,
    padding: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.lg,
    backgroundColor: colours.card,
  },
  cardHead: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  cardTitle: { fontFamily: fonts.bodyExtraBold },
  muted: { color: colours.muted },
  sameHead: {
    minHeight: MIN_TOUCH_TARGET,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  link: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  confirm: {
    alignSelf: 'flex-end',
    minHeight: 36,
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
    marginTop: spacing.xs,
    borderWidth: 2,
    borderColor: colours.primary,
    borderRadius: radii.pill,
  },
  confirmOn: { backgroundColor: colours.primary },
  confirmText: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  confirmTextOn: { color: colours.card, fontFamily: fonts.bodyExtraBold },
});
