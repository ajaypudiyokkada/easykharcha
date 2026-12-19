import React, { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import {
  DEFAULT_PICKER_UNIT,
  PICKER_UNITS,
  type PickerFamily,
  type UnitValue,
} from '../constants/units';
import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Small } from '../ui';
import { MIN_TOUCH_TARGET } from '../ui/constants';
import { nextPickerFamily, unitFamily } from '../units';

const s3 = strings.setup.step3;
const FAMILIES: PickerFamily[] = ['count', 'weight', 'volume'];

type Props = {
  value: UnitValue | '';
  onChange: (unit: UnitValue) => void;
  error?: string;
};

/**
 * Setup UX step 1: the one unit picker. First the kind (Count, Weight, Volume), then a few labels
 * of that kind. An item that already uses a label outside the short lists (tonne, tray, ...) keeps
 * it as an extra choice in its own kind, so editing it never loses its unit.
 */
export function UnitPicker({ value, onChange, error }: Props) {
  const [family, setFamily] = useState<PickerFamily | null>(
    value ? (unitFamily(value) as PickerFamily) : null,
  );
  // A change of `value` from outside (a name guess, loading an item) moves the kind with it. Tapping
  // a kind chip alone does not change `value`, so the value must not override it.
  const valueFamily = value ? (unitFamily(value) as PickerFamily) : null;
  const [seenValueFamily, setSeenValueFamily] = useState(valueFamily);
  const shownFamily = nextPickerFamily(family, seenValueFamily, valueFamily);
  if (seenValueFamily !== valueFamily) {
    setSeenValueFamily(valueFamily);
    setFamily(shownFamily);
  }

  const listed: readonly string[] = shownFamily ? PICKER_UNITS[shownFamily] : [];
  const legacy = value && shownFamily === valueFamily && !listed.includes(value) ? [value] : [];

  return (
    <View style={styles.wrap}>
      <Small style={styles.label}>{s3.unitLabel}</Small>
      <View style={styles.row}>
        {FAMILIES.map((key) => {
          const selected = shownFamily === key;
          return (
            <Pressable
              key={key}
              accessibilityRole="radio"
              accessibilityState={{ checked: selected }}
              onPress={() => {
                setFamily(key);
                // Picking a kind pre-selects its first unit, so the unit is never empty.
                if (!value || unitFamily(value) !== key) onChange(DEFAULT_PICKER_UNIT[key]);
              }}
              style={[styles.chip, selected ? styles.chipSelected : null]}
            >
              <Small style={selected ? styles.chipTextSelected : styles.chipText}>
                {s3.unitFamilyLabels[key]}
              </Small>
            </Pressable>
          );
        })}
      </View>
      {shownFamily ? (
        <View style={styles.row}>
          {[...listed, ...legacy].map((unit) => {
            const selected = value === unit;
            return (
              <Pressable
                key={unit}
                accessibilityRole="radio"
                accessibilityState={{ checked: selected }}
                onPress={() => onChange(unit as UnitValue)}
                style={[styles.chip, selected ? styles.chipSelected : null]}
              >
                <Small style={selected ? styles.chipTextSelected : styles.chipText}>
                  {s3.unitChipLabels[unit] ?? unit}
                </Small>
              </Pressable>
            );
          })}
        </View>
      ) : null}
      {error ? <Small style={styles.errorText}>{error}</Small> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { gap: spacing.sm },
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
  errorText: { color: colours.danger, fontFamily: fonts.bodyExtraBold },
});
