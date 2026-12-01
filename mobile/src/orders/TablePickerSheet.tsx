import React from 'react';
import { Pressable, ScrollView, StyleSheet, View } from 'react-native';

import type { DiningTable } from '../api/tables';
import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Body, Icon, Sheet } from '../ui';
import { MIN_TOUCH_TARGET } from '../ui/constants';

const s = strings.order;

type Props = {
  visible: boolean;
  onClose: () => void;
  tables: DiningTable[];
  /** The chosen table's id, or null for "No table". */
  value: number | null;
  onPick: (id: number | null) => void;
};

/** New order's "Table" dropdown: the shared bottom sheet with a list of large rows ("No table" first),
 * the same pattern as the other pick sheets, never a tiny native select. */
export function TablePickerSheet({ visible, onClose, tables, value, onPick }: Props) {
  const rows: { id: number | null; name: string }[] = [
    { id: null, name: s.noTable },
    ...tables.map((t) => ({ id: t.id, name: t.name })),
  ];
  return (
    <Sheet visible={visible} onClose={onClose} title={s.pickTable}>
      <ScrollView style={styles.list} keyboardShouldPersistTaps="handled">
        <View style={styles.rows}>
          {rows.map((row) => {
            const on = row.id === value;
            return (
              <Pressable
                key={row.id ?? 'none'}
                accessibilityRole="button"
                accessibilityLabel={row.name}
                onPress={() => {
                  onPick(row.id);
                  onClose();
                }}
                style={[styles.row, on ? styles.rowOn : null]}
              >
                <Body style={styles.name}>{row.name}</Body>
                {on ? <Icon name="success" size={20} colour={colours.primary} /> : null}
              </Pressable>
            );
          })}
        </View>
      </ScrollView>
    </Sheet>
  );
}

const styles = StyleSheet.create({
  list: { maxHeight: 420 },
  rows: { gap: spacing.sm },
  row: {
    minHeight: 52,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    backgroundColor: colours.card,
  },
  rowOn: { borderColor: colours.primary, backgroundColor: colours.mint },
  name: { fontFamily: fonts.bodyExtraBold, minHeight: MIN_TOUCH_TARGET - 4, lineHeight: 28 },
});
