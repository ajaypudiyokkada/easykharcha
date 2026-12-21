import React, { useEffect, useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { LOW_STOCK_CATEGORIES } from '../constants/lowStockCategories';
import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Body, Button, Sheet, Small, TextField } from '../ui';
import { NEW_ITEM_MORE_UNITS, NEW_ITEM_UNITS } from './review';

const s = strings.importCount.addNew;

export type NewItemSpec = { name: string; unit: string; category: string | null };

type Props = {
  visible: boolean;
  onClose: () => void;
  /** Prefilled from the suggestion (or the line's own name). */
  initial: NewItemSpec;
  /** Records the new-item choice and asks the server; resolves to an error message, or null when
   * the item is accepted (the sheet then closes). Nothing is created until the count is saved. */
  onSave: (spec: NewItemSpec) => Promise<string | null>;
};

/** Add-new-item sheet (Owner only): name, unit chips, low-stock category chips. */
export function AddNewItemSheet({ visible, onClose, initial, onSave }: Props) {
  const [name, setName] = useState(initial.name);
  const [unit, setUnit] = useState(initial.unit);
  const [category, setCategory] = useState<string | null>(initial.category);
  const [more, setMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (visible) {
      setName(initial.name);
      setUnit(initial.unit);
      setCategory(initial.category);
      setMore(NEW_ITEM_MORE_UNITS.includes(initial.unit));
      setError(null);
    }
    // Reset only when the sheet opens.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [visible]);

  async function save() {
    if (!name.trim()) {
      setError(s.nameNeeded);
      return;
    }
    if (!unit) {
      setError(s.unitNeeded);
      return;
    }
    setBusy(true);
    const problem = await onSave({ name: name.trim(), unit, category });
    setBusy(false);
    if (problem) setError(problem);
  }

  const units = more ? [...NEW_ITEM_UNITS, ...NEW_ITEM_MORE_UNITS] : NEW_ITEM_UNITS;

  return (
    <Sheet visible={visible} onClose={onClose} title={s.title}>
      <View style={styles.stack}>
        <Small style={styles.muted}>{s.lead}</Small>
        <TextField
          label={s.name}
          value={name}
          onChangeText={(value) => {
            setName(value);
            setError(null);
          }}
          error={error ?? undefined}
        />
        <Body style={styles.label}>{s.unit}</Body>
        <View style={styles.chips}>
          {units.map((value) => (
            <Chip
              key={value}
              label={value}
              active={unit === value}
              onPress={() => setUnit(value)}
            />
          ))}
        </View>
        <Button
          label={more ? s.fewerUnits : s.moreUnits}
          variant="link"
          onPress={() => setMore(!more)}
        />
        <Body style={styles.label}>{s.category}</Body>
        <View style={styles.chips}>
          {LOW_STOCK_CATEGORIES.map((option) => (
            <Chip
              key={option.value}
              label={option.label}
              active={category === option.value}
              onPress={() => setCategory(option.value)}
            />
          ))}
        </View>
        <Button label={s.save} variant="primary" onPress={save} loading={busy} />
        <Button label={s.cancel} variant="secondary" onPress={onClose} />
      </View>
    </Sheet>
  );
}

export function Chip({
  label,
  active,
  onPress,
}: {
  label: string;
  active: boolean;
  onPress: () => void;
}) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ selected: active }}
      onPress={onPress}
      style={[styles.chip, active ? styles.chipActive : null]}
    >
      <Small style={active ? styles.chipTextActive : styles.chipText}>{label}</Small>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  stack: { gap: spacing.sm },
  muted: { color: colours.muted },
  label: { fontFamily: fonts.bodyExtraBold },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  chip: {
    minHeight: 44,
    minWidth: 44,
    paddingHorizontal: spacing.md,
    alignItems: 'center',
    justifyContent: 'center',
    borderRadius: radii.pill,
    borderWidth: 2,
    borderColor: colours.mint,
    backgroundColor: colours.card,
  },
  chipActive: { backgroundColor: colours.primary, borderColor: colours.primary },
  chipText: { color: colours.text, fontFamily: fonts.bodyExtraBold },
  chipTextActive: { color: colours.card, fontFamily: fonts.bodyExtraBold },
});
