import React, { useEffect, useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import type { ReviewLine } from '../api/countReview';
import type { StockItem } from '../api/stock';
import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Body, Checkbox, Sheet, Small, TextField } from '../ui';

const s = strings.importCount.pick;

type Props = {
  visible: boolean;
  onClose: () => void;
  line: ReviewLine | null;
  /** Active (not hidden) stock items only. */
  items: StockItem[];
  canAddNew: boolean;
  onPick: (item: StockItem, remember: boolean) => void;
  onAddNew: () => void;
  onSkip: () => void;
  onEditName: () => void;
};

/** "Pick an item": the server's closest matches first, then a searchable list of the business's
 * own stock items, with "Add as new item" (Owner) and "Skip this line" at the bottom. */
export function PickStockItemSheet({
  visible,
  onClose,
  line,
  items,
  canAddNew,
  onPick,
  onAddNew,
  onSkip,
  onEditName,
}: Props) {
  const [query, setQuery] = useState('');
  const [remember, setRemember] = useState(true);

  useEffect(() => {
    if (visible) {
      setQuery('');
      setRemember(true);
    }
  }, [visible]);

  const alternatives = line
    ? [
        ...(line.match.stock_item_id !== null
          ? [{ stock_item_id: line.match.stock_item_id, name: line.match.stock_item_name ?? '' }]
          : []),
        ...line.match.alternatives,
      ]
    : [];
  const suggestedItems = alternatives
    .map((alt) => items.find((item) => item.id === alt.stock_item_id))
    .filter((item): item is StockItem => item !== undefined);
  const needle = query.trim().toLowerCase();
  const shown = items.filter((item) => item.name.toLowerCase().includes(needle));

  return (
    <Sheet visible={visible} onClose={onClose} title={s.title}>
      <View style={styles.stack}>
        <Body style={styles.muted}>{s.lead}</Body>
        <Body style={styles.name}>{line?.name_english?.trim() || line?.name_as_written || ''}</Body>
        <Pressable accessibilityRole="button" onPress={onEditName} style={styles.row}>
          <Body style={styles.name}>{s.typeName}</Body>
        </Pressable>

        {suggestedItems.length > 0 && needle === '' ? (
          <>
            <Small style={styles.muted}>{s.suggested}</Small>
            {suggestedItems.map((item) => (
              <ItemRow key={`s${item.id}`} item={item} onPress={() => onPick(item, remember)} />
            ))}
          </>
        ) : null}

        <TextField label={s.search} value={query} onChangeText={setQuery} clearable />
        {items.length === 0 ? <Small style={styles.muted}>{s.none}</Small> : null}
        {items.length > 0 && shown.length === 0 ? (
          <Small style={styles.muted}>{s.noMatch}</Small>
        ) : null}
        {shown.map((item) => (
          <ItemRow key={item.id} item={item} onPress={() => onPick(item, remember)} />
        ))}

        <Checkbox title={s.remember} checked={remember} onChange={setRemember} />

        {canAddNew ? (
          <Pressable accessibilityRole="button" onPress={onAddNew} style={styles.row}>
            <Body style={styles.name}>{s.addNew}</Body>
          </Pressable>
        ) : null}
        <Pressable accessibilityRole="button" onPress={onSkip} style={styles.row}>
          <Body style={styles.name}>{s.skip}</Body>
        </Pressable>
      </View>
    </Sheet>
  );
}

function ItemRow({ item, onPress }: { item: StockItem; onPress: () => void }) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={item.name}
      onPress={onPress}
      style={styles.row}
    >
      <View style={styles.flex}>
        <Body style={styles.name}>{item.name}</Body>
        <Small style={styles.muted}>{item.unit}</Small>
      </View>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  stack: { gap: spacing.sm },
  flex: { flex: 1, minWidth: 0 },
  muted: { color: colours.muted },
  name: { fontFamily: fonts.bodyExtraBold },
  row: {
    minHeight: 56,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    padding: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    backgroundColor: colours.card,
  },
});
