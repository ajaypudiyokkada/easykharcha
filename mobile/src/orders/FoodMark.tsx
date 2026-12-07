import React from 'react';
import { StyleSheet, View } from 'react-native';

import type { FoodType } from '../api/stock';
import { strings } from '../strings';
import { colours } from '../theme/tokens';

const COLOUR: Record<Exclude<FoodType, ''>, string> = {
  veg: colours.success,
  non_veg: colours.danger,
  egg: colours.warning,
};

/** The usual Indian food mark: a square outline with a dot. Nothing is drawn for "not set". The
 * colour is never the only signal: the mark carries a spoken label. */
export function FoodMark({ type }: { type: FoodType }) {
  if (type === '') return null;
  const colour = COLOUR[type];
  return (
    <View
      accessible
      accessibilityRole="image"
      accessibilityLabel={strings.dishForm.foodTypes[type]}
      style={[styles.box, { borderColor: colour }]}
    >
      <View style={[styles.dot, { backgroundColor: colour }]} />
    </View>
  );
}

const styles = StyleSheet.create({
  box: {
    width: 16,
    height: 16,
    borderWidth: 2,
    borderRadius: 3,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colours.card,
  },
  dot: { width: 6, height: 6, borderRadius: 3 },
});
