import React from 'react';
import { StyleSheet, View } from 'react-native';

import type { LineChoice, ListedTwiceMode, ReviewLine } from '../api/countReview';
import type { StockItem } from '../api/stock';
import { formatQtyPlural } from '../format';
import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Body, Button, Checkbox, Small, TextField } from '../ui';
import { Chip } from './AddNewItemSheet';
import { UNIT_ANSWERS, UNIT_CHOICES, attentionFor, baseUnitOf } from './review';

const s = strings.importCount.review;

type Props = {
  line: ReviewLine;
  choice: LineChoice | undefined;
  /** The stock item this line is (or provisionally is) against — for its unit and saved pack size. */
  item: StockItem | undefined;
  listedTwice: Record<string, ListedTwiceMode>;
  isOwner: boolean;
  onChange: (patch: Partial<LineChoice>) => void;
  onAccept: () => void;
  onPick: () => void;
  onAddNew: () => void;
  onSkip: () => void;
  onUndo: () => void;
  onListedTwice: (mode: ListedTwiceMode) => void;
  onEditName: () => void;
  /** The server's reason this line was refused when the count was being saved. */
  error?: string;
};

/** One line of the sheet. What it shows comes from the server's evaluation of the line; the buttons
 * only record the owner's choice. */
export function LineCard({
  line,
  choice,
  item,
  listedTwice,
  isOwner,
  onChange,
  onAccept,
  onPick,
  onAddNew,
  onSkip,
  onUndo,
  onListedTwice,
  onEditName,
  error,
}: Props) {
  const skipped = line.decision === 'skip' || line.decision === 'uncounted';
  const attention = attentionFor(line, choice, listedTwice);
  const unresolved = line.decision === null;
  const status = line.match.status;
  const quantityText = choice?.quantity ?? (line.quantity === null ? '' : String(line.quantity));
  const unitValue = choice?.unit ?? line.unit_as_written;
  const suggestion = line.suggested_new_item;
  const flags = line.flags;
  // The corrected English reading is the name; the sheet's own spelling sits beneath it.
  const displayName = line.name_english?.trim() || line.name_as_written;
  const showWritten =
    displayName.trim().toLowerCase() !== line.name_as_written.trim().toLowerCase();
  const countedUnit = item?.unit ?? line.new_item?.unit ?? '';
  const baseUnit = baseUnitOf(countedUnit);
  const saved = item?.pack_size_base_qty ?? null;

  if (skipped) {
    return (
      <View style={[styles.card, styles.skippedCard]}>
        {error ? <Small style={styles.errorText}>{error}</Small> : null}
        <Body style={styles.name}>{displayName}</Body>
        {showWritten ? (
          <Small style={styles.muted}>{s.writtenOnSheet(line.name_as_written)}</Small>
        ) : null}
        <Small style={styles.muted}>{s.skipped}</Small>
        <Button label={s.undo} variant="link" onPress={onUndo} />
      </View>
    );
  }

  return (
    <View style={[styles.card, attention || error ? styles.attentionCard : null]}>
      {error ? <Small style={styles.errorText}>{error}</Small> : null}
      <View style={styles.titleRow}>
        <Body style={[styles.name, styles.flex]}>{displayName}</Body>
        {flags.includes('low_confidence') ? (
          <View style={styles.badge}>
            <Small style={styles.badgeText}>{s.lowConfidence}</Small>
          </View>
        ) : null}
      </View>

      {showWritten ? (
        <Small style={styles.muted}>{s.writtenOnSheet(line.name_as_written)}</Small>
      ) : null}
      <Button label={strings.importCount.editName.action} variant="link" onPress={onEditName} />

      {/* Who this line is */}
      {line.decision === 'item' && item ? (
        <Small style={styles.good}>{s.lineMatched(item.name)}</Small>
      ) : null}
      {line.decision === 'new_item' && line.new_item ? (
        <Small style={styles.good}>
          {s.newItem}: {s.newItemLine(line.new_item.name, line.new_item.unit)}
        </Small>
      ) : null}

      {unresolved && status === 'check_match' ? (
        <View style={styles.block}>
          <Body style={styles.name}>{s.looksLike(line.match.stock_item_name ?? '')}</Body>
          {line.match.variant_differs ? (
            <Small style={styles.warn}>{s.differentVariant}</Small>
          ) : null}
          <Checkbox
            title={s.remember}
            checked={choice?.remember ?? line.match.remember_default !== false}
            onChange={(checked) => onChange({ remember: checked })}
          />
          <View style={styles.actions}>
            <View style={styles.flex}>
              <Button label={s.yes} variant="primary" onPress={onAccept} />
            </View>
            <View style={styles.flex}>
              <Button label={s.change} variant="secondary" onPress={onPick} />
            </View>
          </View>
        </View>
      ) : null}

      {unresolved && status !== 'check_match' ? (
        <View style={styles.block}>
          {suggestion ? (
            isOwner ? (
              <Button label={s.addAsNew} variant="primary" onPress={onAddNew} />
            ) : (
              <Small style={styles.warn}>{s.askOwner}</Small>
            )
          ) : null}
          <Button label={s.pickItem} variant="secondary" onPress={onPick} />
        </View>
      ) : null}
      {unresolved && status === 'check_match' && suggestion && isOwner ? (
        <Button label={s.addAsNew} variant="link" onPress={onAddNew} />
      ) : null}

      {/* Quantity and unit: editable on every line */}
      <View style={styles.qtyRow}>
        <View style={styles.qtyField}>
          <TextField
            label={s.quantity}
            value={quantityText}
            keyboardType="decimal-pad"
            onChangeText={(value) => onChange({ quantity: value })}
          />
        </View>
        <View style={styles.unitField}>
          <Small style={styles.label}>{s.unit}</Small>
          {React.createElement(
            'select',
            {
              'aria-label': `${s.unit}: ${line.name_as_written}`,
              value: unitValue,
              onChange: (event: { target: { value: string } }) =>
                onChange({ unit: event.target.value }),
              style: {
                minHeight: 48,
                borderRadius: radii.md,
                border: `2px solid ${colours.mint}`,
                padding: `0 ${spacing.sm}px`,
                fontFamily: fonts.body,
                fontSize: 16,
                color: colours.text,
                backgroundColor: colours.card,
              },
            },
            ...[...new Set(['', ...UNIT_CHOICES, unitValue])].map((value) => (
              <option key={value} value={value}>
                {value === '' ? '-' : value}
              </option>
            )),
          )}
        </View>
      </View>

      {/* Issues, each with its own fix */}
      {!unresolved && line.unit_state === 'needs_quantity' ? (
        <Small style={styles.warn}>{s.needsQuantity}</Small>
      ) : null}
      {line.unit_state === 'unit_not_clear' ? (
        <View style={styles.block}>
          <Small style={styles.warn}>
            {s.unitNotClear}. {s.unitNotClearBody}
          </Small>
          <View style={styles.chips}>
            {UNIT_ANSWERS.map((unit) => (
              <Chip
                key={unit}
                label={unit}
                active={choice?.unit === unit}
                onPress={() => onChange({ unit })}
              />
            ))}
          </View>
        </View>
      ) : null}
      {!unresolved && line.unit_state === 'missing_unit' ? (
        <View style={styles.block}>
          <Small style={styles.warn}>{s.missingUnit}</Small>
          <View style={styles.chips}>
            {[...new Set([line.unit_suggestion ?? countedUnit, ...UNIT_CHOICES])]
              .filter(Boolean)
              .map((unit) => (
                <Chip
                  key={unit}
                  label={unit}
                  active={choice?.unit === unit}
                  onPress={() => onChange({ unit })}
                />
              ))}
          </View>
        </View>
      ) : null}
      {!unresolved && line.unit_state === 'unit_mismatch' ? (
        <View style={styles.block}>
          <Small style={styles.warn}>{s.unitMismatch(unitValue || '-', countedUnit)}</Small>
          <View style={styles.chips}>
            {[...new Set([line.unit_suggestion ?? countedUnit, ...UNIT_CHOICES])]
              .filter(Boolean)
              .map((unit) => (
                <Chip
                  key={unit}
                  label={unit}
                  active={choice?.unit === unit}
                  onPress={() => onChange({ unit })}
                />
              ))}
          </View>
        </View>
      ) : null}
      {!unresolved && line.unit_state === 'needs_pack_size' ? (
        <View style={styles.block}>
          <TextField
            label={s.packSize(unitValue || 'pack', baseUnit, item?.name ?? line.new_item?.name)}
            value={choice?.packSize ?? ''}
            keyboardType="decimal-pad"
            onChangeText={(value) => onChange({ packSize: value })}
          />
          <Checkbox
            title={s.packSizeRemember}
            checked={choice?.packRemember !== false}
            onChange={(checked) => onChange({ packRemember: checked })}
          />
        </View>
      ) : null}
      {flags.includes('pack_size_differs') ? (
        <View style={styles.block}>
          <Small style={styles.warn}>{s.packSizeDiffers(String(saved ?? ''), baseUnit)}</Small>
          <View style={styles.actions}>
            <View style={styles.flex}>
              <Button
                label={s.useNewSize}
                variant={choice?.updatePackSize ? 'primary' : 'secondary'}
                onPress={() => onChange({ updatePackSize: true })}
              />
            </View>
            <View style={styles.flex}>
              <Button
                label={s.keepSaved}
                variant={choice?.updatePackSize === false ? 'primary' : 'secondary'}
                onPress={() => onChange({ updatePackSize: false, packSize: '' })}
              />
            </View>
          </View>
        </View>
      ) : null}
      {flags.includes('unusual_quantity') ? (
        <View style={styles.block}>
          <Small style={styles.warn}>{s.unusual(`${quantityText} ${unitValue}`.trim())}</Small>
          <Checkbox
            title={s.unusualRight}
            checked={choice?.confirmUnusual === true}
            onChange={(checked) => onChange({ confirmUnusual: checked })}
          />
        </View>
      ) : null}
      {flags.includes('listed_twice') && line.resolved_stock_item_id !== null ? (
        <View style={styles.block}>
          <Small style={styles.warn}>
            {listedTwice[String(line.resolved_stock_item_id)] === 'keep_last'
              ? s.keepLastNote
              : line.group_total?.total
                ? s.groupTotal(
                    line.group_total.lines,
                    formatQtyPlural(line.group_total.total, line.group_total.unit),
                  )
                : line.group_total
                  ? s.groupTotalWaiting(line.group_total.lines)
                  : s.listedTwice}
          </Small>
          <Button
            label={
              listedTwice[String(line.resolved_stock_item_id)] === 'keep_last'
                ? s.addTogether
                : s.keepLast
            }
            variant="link"
            onPress={() =>
              onListedTwice(
                listedTwice[String(line.resolved_stock_item_id)] === 'keep_last'
                  ? 'add_together'
                  : 'keep_last',
              )
            }
          />
        </View>
      ) : null}
      {flags.includes('new_item_name_exists') ? (
        <Small style={styles.warn}>{s.nameExists}</Small>
      ) : null}
      {flags.includes('fractional_count') ? (
        <Small style={styles.muted}>{s.fractional}</Small>
      ) : null}
      {flags.includes('check_quantity') ? (
        <Small style={styles.muted}>{s.checkQuantity}</Small>
      ) : null}

      <Button label={s.skip} variant="link" onPress={onSkip} />
    </View>
  );
}

const styles = StyleSheet.create({
  card: {
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.lg,
    padding: spacing.md,
    gap: spacing.sm,
    backgroundColor: colours.card,
  },
  attentionCard: { borderColor: colours.highlight },
  errorText: { color: colours.danger, fontFamily: fonts.bodyExtraBold },
  skippedCard: { opacity: 0.75 },
  flex: { flex: 1, minWidth: 0 },
  titleRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  name: { fontFamily: fonts.bodyExtraBold },
  muted: { color: colours.muted },
  good: { color: colours.success, fontFamily: fonts.bodyExtraBold },
  warn: { color: colours.warning, fontFamily: fonts.bodyBold },
  label: { fontFamily: fonts.bodyExtraBold },
  block: { gap: spacing.sm },
  actions: { flexDirection: 'row', gap: spacing.sm },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  qtyRow: { flexDirection: 'row', gap: spacing.sm, alignItems: 'flex-end' },
  qtyField: { flex: 1, minWidth: 0 },
  unitField: { width: 112, gap: spacing.xs },
  badge: {
    minHeight: 28,
    justifyContent: 'center',
    paddingHorizontal: spacing.sm,
    borderRadius: radii.pill,
    backgroundColor: colours.background,
    borderWidth: 1,
    borderColor: colours.warning,
  },
  badgeText: { color: colours.warning, fontFamily: fonts.bodyExtraBold },
});
