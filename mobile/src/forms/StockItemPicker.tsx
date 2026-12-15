import React, { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Icon, Small, TextField } from '../ui';

const s = strings.purchase;
const RECENT_COUNT = 8;

type PickerItem = { id: number; name: string; last_purchased_at?: string | null };

type Props<T extends PickerItem> = {
  items: T[];
  selectedId: number | null;
  onPick: (item: T) => void;
};

/** The stock item chips for one line: a search box above them (once there are more than 8 items), the
 * 8 most recently bought items first, and "Show all" for the rest. Typing filters every item. Shared by
 * Record purchase and Record wastage. */
export function StockItemPicker<T extends PickerItem>({ items, selectedId, onPick }: Props<T>) {
  const [search, setSearch] = useState('');
  const [showAll, setShowAll] = useState(false);
  const key = search.trim().toLowerCase();
  const recentFirst = [...items].sort((a, b) => {
    if (a.last_purchased_at && b.last_purchased_at) {
      return b.last_purchased_at.localeCompare(a.last_purchased_at);
    }
    if (a.last_purchased_at) return -1;
    if (b.last_purchased_at) return 1;
    return a.name.localeCompare(b.name);
  });
  let shown: T[];
  if (key) shown = recentFirst.filter((item) => item.name.toLowerCase().includes(key));
  else if (showAll) shown = recentFirst;
  else {
    shown = recentFirst.slice(0, RECENT_COUNT);
    const picked = recentFirst.find((item) => item.id === selectedId);
    if (picked && !shown.includes(picked)) shown = [picked, ...shown];
  }
  const hiddenCount = items.length - shown.length;
  return (
    <View style={styles.wrap}>
      {items.length > RECENT_COUNT ? (
        <TextField
          label={s.searchItems}
          value={search}
          onChangeText={setSearch}
          clearable
          placeholder={s.searchItems}
          left={<Icon name="search" size={16} colour={colours.muted} />}
        />
      ) : null}
      <View style={styles.chips}>
        {shown.map((item) => {
          const selected = selectedId === item.id;
          return (
            <Pressable
              key={item.id}
              accessibilityRole="radio"
              accessibilityState={{ checked: selected }}
              onPress={() => onPick(item)}
              style={[styles.chip, selected ? styles.chipSelected : null]}
            >
              <Small style={selected ? styles.chipTextSelected : styles.chipText}>
                {item.name}
              </Small>
            </Pressable>
          );
        })}
      </View>
      {key && shown.length === 0 ? <Small style={styles.error}>{s.noItemsMatch}</Small> : null}
      {!key && (hiddenCount > 0 || showAll) && items.length > RECENT_COUNT ? (
        <Pressable accessibilityRole="button" onPress={() => setShowAll((current) => !current)}>
          <Small style={styles.showAll}>
            {showAll ? s.showFewerItems : s.showAllItems(items.length)}
          </Small>
        </Pressable>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { gap: spacing.sm, minWidth: 0 },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  chip: {
    minHeight: 44,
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
  showAll: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  error: { color: colours.danger, fontFamily: fonts.bodyExtraBold },
});
