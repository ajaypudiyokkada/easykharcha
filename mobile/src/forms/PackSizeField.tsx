import React, { useEffect, useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Small, TextField } from '../ui';
import { MIN_TOUCH_TARGET } from '../ui/constants';
import {
  MAJOR_UNIT_FACTOR,
  MAJOR_UNIT_FOR_FAMILY,
  PACK_NAMES,
  parseDecimalInput,
  unitFamily,
} from '../units';
import { LOOSE_PACK } from './packs';

const ai = strings.addItem;

type Props = {
  /** A pack name, or LOOSE_PACK. */
  packName: string;
  onPackName: (name: string) => void;
  /** The pack size in the item's base unit (pieces, g, ml), as stored. */
  size: string;
  onSize: (size: string) => void;
  /** The item's own unit ("can", "kg", "L"). */
  unit: string;
  error?: string;
};

function factorFor(unit: string): number {
  return MAJOR_UNIT_FOR_FAMILY[unitFamily(unit)] === unit ? MAJOR_UNIT_FACTOR : 1;
}

function shown(size: string, factor: number): string {
  const n = parseDecimalInput(size);
  return n === null ? size : String(Number((n / factor).toFixed(3)));
}

/** "Bought in [Loose (pieces)] [crate] [box] …" — loose is the default; a named pack asks
 * "1 crate = how many cans". The size is typed in the item's own unit (kg, L) and stored in its
 * base unit (g, ml). */
export function PackSizeField({ packName, onPackName, size, onSize, unit, error }: Props) {
  const family = unitFamily(unit);
  const factor = factorFor(unit);
  const loose = packName === LOOSE_PACK;
  const unitText = family === 'count' ? ai.plural(unit) : unit;
  const [text, setText] = useState(() => shown(size, factor));

  // Follow the stored size when something other than typing changes it (unit switched, form reset).
  useEffect(() => {
    const typed = parseDecimalInput(text);
    const inSync =
      typed === null
        ? text.trim() === ''
          ? size.trim() === ''
          : size === text
        : Number((typed * factor).toFixed(3)) === Number(size);
    if (!inSync) setText(shown(size, factor));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [size, factor]);

  function handleText(next: string) {
    setText(next);
    const n = parseDecimalInput(next);
    if (next.trim() === '') onSize('');
    else if (n === null) onSize(next);
    else onSize(String(Number((n * factor).toFixed(3))));
  }

  function pick(name: string) {
    if (name === LOOSE_PACK) {
      setText('');
      onSize('');
    }
    onPackName(name);
  }

  const options = [LOOSE_PACK, ...PACK_NAMES];
  return (
    <View style={styles.wrap}>
      <Small style={styles.label}>{ai.boughtInLabel}</Small>
      <View style={styles.row}>
        {options.map((name) => {
          const selected = packName === name;
          return (
            <Pressable
              key={name}
              accessibilityRole="radio"
              accessibilityState={{ checked: selected }}
              onPress={() => pick(name)}
              style={[styles.chip, selected ? styles.chipSelected : null]}
            >
              <Small style={selected ? styles.chipTextSelected : styles.chipText}>
                {name === LOOSE_PACK ? ai.looseLabel(family, unitText) : name}
              </Small>
            </Pressable>
          );
        })}
      </View>
      {loose ? null : (
        <TextField
          label={ai.packSizeLabel(packName, unitText)}
          value={text}
          onChangeText={handleText}
          placeholder={ai.packSizePlaceholder}
          keyboardType="decimal-pad"
          error={error}
        />
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { gap: spacing.sm, minWidth: 0 },
  label: { fontFamily: fonts.bodyExtraBold, color: colours.text },
  row: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  chip: {
    minHeight: MIN_TOUCH_TARGET,
    paddingHorizontal: spacing.lg,
    justifyContent: 'center',
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.pill,
    backgroundColor: colours.card,
  },
  chipSelected: { borderColor: colours.primary, backgroundColor: colours.mint },
  chipText: { color: colours.text },
  chipTextSelected: { color: colours.text, fontFamily: fonts.bodyExtraBold },
});
