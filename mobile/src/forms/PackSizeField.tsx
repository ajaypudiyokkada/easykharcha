import React from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Small, TextField } from '../ui';
import { MIN_TOUCH_TARGET } from '../ui/constants';
import { PACK_NAMES } from '../units';

const ai = strings.addItem;

type Props = {
  packName: string;
  onPackName: (name: string) => void;
  size: string;
  onSize: (size: string) => void;
  /** The unit the pack holds, plural ("cans"). */
  unitPlural: string;
  error?: string;
};

/** "Bought in [crate] of [24] cans" — what a pack is called, and how many are in it. */
export function PackSizeField({ packName, onPackName, size, onSize, unitPlural, error }: Props) {
  return (
    <View style={styles.wrap}>
      <Small style={styles.label}>{ai.boughtInLabel}</Small>
      <View style={styles.row}>
        {PACK_NAMES.map((name) => {
          const selected = packName === name;
          return (
            <Pressable
              key={name}
              accessibilityRole="radio"
              accessibilityState={{ checked: selected }}
              onPress={() => onPackName(name)}
              style={[styles.chip, selected ? styles.chipSelected : null]}
            >
              <Small style={selected ? styles.chipTextSelected : styles.chipText}>{name}</Small>
            </Pressable>
          );
        })}
      </View>
      <TextField
        label={ai.packSizeLabel(packName, unitPlural)}
        value={size}
        onChangeText={onSize}
        placeholder={ai.packSizePlaceholder}
        keyboardType="decimal-pad"
        error={error}
      />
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
