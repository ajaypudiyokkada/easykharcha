import React from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Small } from '../ui';
import { MIN_TOUCH_TARGET } from '../ui/constants';

/** A row of single-choice chips (payment mode, search filter). Wraps instead of scrolling sideways. */
export function ChoiceChips<T extends string>({
  options,
  value,
  onChange,
}: {
  options: { value: T; label: string }[];
  value: T;
  onChange: (next: T) => void;
}) {
  return (
    <View style={styles.row} accessibilityRole="radiogroup">
      {options.map((option) => {
        const selected = option.value === value;
        return (
          <Pressable
            key={option.value}
            accessibilityRole="radio"
            accessibilityState={{ checked: selected }}
            onPress={() => onChange(option.value)}
            style={[styles.chip, selected ? styles.chipOn : null]}
          >
            <Small style={selected ? styles.textOn : styles.text}>{option.label}</Small>
          </Pressable>
        );
      })}
    </View>
  );
}

const styles = StyleSheet.create({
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
  chipOn: { borderColor: colours.primary, backgroundColor: colours.mint },
  text: { color: colours.text },
  textOn: { color: colours.text, fontFamily: fonts.bodyExtraBold },
});
