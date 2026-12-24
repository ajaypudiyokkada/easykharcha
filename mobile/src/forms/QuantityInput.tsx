import React from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { formatIndianNumber } from '../format';
import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Small, TextField } from '../ui';
import { MIN_TOUCH_TARGET } from '../ui/constants';
import {
  MAJOR_UNIT_FOR_FAMILY,
  PACK_ENTRY_UNITS,
  type UnitStockItem,
  entryUnitsFor,
  convertEntryQuantity,
  parseDecimalInput,
  pluralUnit,
  unitFor,
} from '../units';

/** The item's sensibly-chosen default entry unit: kg/L for a weight/volume item (most purchase,
 * count and wastage amounts are bulk, bought/measured by the kg or L), its own unit otherwise
 * (pieces, pack, dozen, ... have no major-unit roll-up). Recipe-ingredient amounts are small
 * (grams/ml per portion), so DishRecipeForm passes `preference="base"` to default to the item's own
 * stored unit instead. */
export function defaultEntryUnit(
  stockItem: UnitStockItem,
  preference: 'major' | 'base' = 'major',
): string {
  if (preference === 'major') {
    const major = MAJOR_UNIT_FOR_FAMILY[stockItem.unit_family];
    if (major) return major;
  }
  return stockItem.unit;
}

type Props = {
  label: string;
  quantity: string;
  onQuantityChange: (text: string) => void;
  /** null/'' means "the item's own base unit". */
  entryUnit: string | null;
  onEntryUnitChange: (unit: string) => void;
  stockItem: UnitStockItem;
  error?: string;
  missingPackSizeHint?: string;
  /** Shows the unit beside the label when there is only one to pick ("Amount (can)"). */
  showUnitInLabel?: boolean;
  /** Under the field, "2 crates = 48 cans" while a pack is the entry unit. */
  showConversion?: boolean;
  /** Words the conversion as "0.005 pack (≈5 g)" — a small amount in a pack, not an exact swap. */
  approximateConversion?: boolean;
};

/**
 * Step U1b-3a: the shared quantity-entry control for purchases, stock counts, wastage and dish
 * ingredients — a number field plus a row of unit chips built from `entryUnitsFor` (the item's own
 * unit, its kg/L/tonne alias if it has one, and its packet/bag/tin/bottle/box choices once a pack
 * size is set). Sends whichever unit is picked as `entry_unit`; the API converts it down to the
 * item's stored base unit.
 */
/** True for an item counted by weight or volume that has no pack size yet. */
export function lacksPackSize(stockItem: UnitStockItem): boolean {
  return (
    MAJOR_UNIT_FOR_FAMILY[stockItem.unit_family] !== undefined && !stockItem.pack_size_base_qty
  );
}

export function QuantityInput({
  label,
  quantity,
  onQuantityChange,
  entryUnit,
  onEntryUnitChange,
  stockItem,
  error,
  missingPackSizeHint,
  showUnitInLabel,
  showConversion,
  approximateConversion,
}: Props) {
  const allUnits = Object.keys(entryUnitsFor(stockItem)).sort();
  // An item with a named pack offers that pack ("crates") and its own unit ("cans") only.
  const packName = stockItem.pack_size_base_qty ? stockItem.pack_name : undefined;
  const offered = packName
    ? allUnits.filter((unit) => !PACK_ENTRY_UNITS.has(unit) || unit === packName)
    : allUnits;
  // "tonne" is no longer offered as a choice (nobody enters a recipe in tonnes); it still converts
  // correctly for a line that already uses it.
  const units = offered.filter((unit) => unit !== 'tonne' || entryUnit === 'tonne');
  const selected = entryUnit || stockItem.unit;
  const showPackSizePrompt =
    missingPackSizeHint &&
    MAJOR_UNIT_FOR_FAMILY[stockItem.unit_family] !== undefined &&
    !stockItem.pack_size_base_qty;

  let conversion: string | null = null;
  if (showConversion && PACK_ENTRY_UNITS.has(selected)) {
    const typed = parseDecimalInput(quantity);
    if (typed !== null && typed > 0) {
      try {
        const base = convertEntryQuantity(typed, selected, stockItem);
        const from = `${formatIndianNumber(typed)} ${unitFor(selected, typed)}`;
        const to = `${formatIndianNumber(base)} ${unitFor(stockItem.unit, base)}`;
        conversion = approximateConversion
          ? strings.purchase.conversionApprox(from, to)
          : strings.purchase.conversion(from, to);
      } catch {
        conversion = null;
      }
    }
  }

  return (
    <View style={styles.wrap}>
      <TextField
        label={showUnitInLabel ? `${label} (${pluralUnit(selected)})` : label}
        value={quantity}
        onChangeText={onQuantityChange}
        keyboardType="decimal-pad"
        error={error}
      />
      {units.length > 1 ? (
        <View style={styles.chips}>
          {units.map((unit) => {
            const isSelected = unit === selected;
            return (
              <Pressable
                key={unit}
                accessibilityRole="radio"
                accessibilityState={{ checked: isSelected }}
                onPress={() => onEntryUnitChange(unit)}
                style={[styles.chip, isSelected ? styles.chipSelected : null]}
              >
                <Small style={isSelected ? styles.chipTextSelected : styles.chipText}>
                  {pluralUnit(unit)}
                </Small>
              </Pressable>
            );
          })}
        </View>
      ) : null}
      {conversion ? <Small style={styles.hint}>{conversion}</Small> : null}
      {showPackSizePrompt ? <Small style={styles.hint}>{missingPackSizeHint}</Small> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: {
    gap: spacing.xs,
  },
  chips: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.sm,
  },
  chip: {
    minHeight: MIN_TOUCH_TARGET,
    minWidth: MIN_TOUCH_TARGET,
    paddingHorizontal: spacing.lg,
    justifyContent: 'center',
    alignItems: 'center',
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.pill,
    backgroundColor: colours.card,
  },
  chipSelected: {
    borderColor: colours.primary,
    backgroundColor: colours.mint,
  },
  chipText: {
    color: colours.text,
  },
  chipTextSelected: {
    color: colours.text,
    fontFamily: fonts.bodyExtraBold,
  },
  hint: {
    color: colours.muted,
  },
});
