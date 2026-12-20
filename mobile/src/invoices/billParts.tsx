import React, { useState } from 'react';
import { Pressable, StyleSheet, TextInput, View } from 'react-native';

import { strings } from '../strings';
import { colours, fonts, radii, spacing, type } from '../theme/tokens';
import { Body, Icon, Small } from '../ui';
import { MIN_TOUCH_TARGET } from '../ui/constants';
import type { InvoiceLineDraft } from './draft';
import { formatPaise, lineAmountPaise } from './money';
import { quantityMilli, ratePaise } from './validate';

/** Shared by Create invoice (app/invoices/new.tsx) and New order (app/orders/new.tsx): the item card,
 * the totals block and the review summary row. Moved out of new.tsx unchanged in behaviour. */
const s = strings.invoice;
const g = strings.gstInvoice;

/** "220.00" (an API price) -> "220"; "220.50" stays. */
export function plainRate(price: string): string {
  return price.replace(/\.00$/, '');
}

export function lineAmount(line: InvoiceLineDraft): number | null {
  const qty = quantityMilli(line);
  const rate = ratePaise(line);
  return qty !== null && rate !== null ? lineAmountPaise(qty, rate) : null;
}

export function SummaryRow({
  label,
  value,
  muted,
  action,
}: {
  label: string;
  value: string;
  muted?: boolean;
  action?: { label: string; onPress: () => void };
}) {
  return (
    <View style={styles.summaryRow}>
      <Small style={styles.muted}>{label}</Small>
      <View style={styles.summaryValue}>
        <Body style={muted ? styles.muted : styles.lineName}>{value}</Body>
        {action ? (
          <Pressable accessibilityRole="button" onPress={action.onPress} style={styles.linkBtn}>
            <Small style={styles.linkText}>{action.label}</Small>
          </Pressable>
        ) : null}
      </View>
    </View>
  );
}

export function TotalsBlock({
  totals,
  taxEnabled,
  taxRateLabel,
  gst,
  note,
}: {
  totals: { subtotal: number; tax: number; total: number };
  taxEnabled: boolean;
  taxRateLabel: string;
  gst?: { half: number; rateHalf: string } | null;
  note?: string;
}) {
  return (
    <View style={styles.totals}>
      {gst ? (
        <>
          <View style={styles.totalRow}>
            <Body style={styles.muted}>{g.taxableValue}</Body>
            <Body>{formatPaise(totals.subtotal)}</Body>
          </View>
          <View style={styles.totalRow}>
            <Body style={styles.muted}>{g.cgst(gst.rateHalf)}</Body>
            <Body>{formatPaise(gst.half)}</Body>
          </View>
          <View style={styles.totalRow}>
            <Body style={styles.muted}>{g.sgst(gst.rateHalf)}</Body>
            <Body>{formatPaise(gst.half)}</Body>
          </View>
        </>
      ) : null}
      {taxEnabled ? (
        <>
          <View style={styles.totalRow}>
            <Body style={styles.muted}>{s.subtotal}</Body>
            <Body>{formatPaise(totals.subtotal)}</Body>
          </View>
          <View style={styles.totalRow}>
            <Body style={styles.muted}>{s.taxRow(taxRateLabel)}</Body>
            <Body>{formatPaise(totals.tax)}</Body>
          </View>
        </>
      ) : null}
      <View style={styles.totalRow}>
        <Body style={styles.lineName}>{gst ? g.invoiceTotal : s.total}</Body>
        <Body style={styles.totalValue}>{formatPaise(totals.total)}</Body>
      </View>
      {note ? <Small style={styles.muted}>{note}</Small> : null}
    </View>
  );
}

/** Laptop order panel: one row per item (name, - qty +, amount). Tapping the row opens Rate, the note
 * and Remove; the screen keeps only one row open at a time. */
export function WideLineRow({
  line,
  amount,
  errors,
  expanded,
  onToggle,
  onRate,
  onQuantity,
  onStep,
  onRemove,
  onNote,
}: {
  line: InvoiceLineDraft;
  amount: number;
  errors?: { quantity?: string; rate?: string };
  expanded: boolean;
  onToggle: () => void;
  onRate: (value: string) => void;
  onQuantity: (value: string) => void;
  onStep: (delta: number) => void;
  onRemove: () => void;
  /** New order only; without it the row has no note box (an invoice line has no note). */
  onNote?: (value: string) => void;
}) {
  const hasNote = (line.note ?? '') !== '';
  return (
    <View style={[styles.wideRow, expanded || errors ? styles.wideRowOpen : null]}>
      <View style={styles.wideRowTop}>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={line.name}
          accessibilityState={{ expanded }}
          onPress={onToggle}
          style={styles.wideName}
        >
          <Body style={styles.lineName} numberOfLines={2}>
            {line.name}
          </Body>
          {hasNote && !expanded ? (
            <Small style={styles.muted} numberOfLines={1}>
              {line.note}
            </Small>
          ) : null}
        </Pressable>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={s.decrease}
          onPress={() => onStep(-1)}
          style={styles.wideStep}
        >
          <Icon name="minus" size={16} colour={colours.primary} />
        </Pressable>
        <TextInput
          accessibilityLabel={`${s.quantityLabel} ${line.name}`}
          value={line.quantity}
          onChangeText={(text) => onQuantity(text.replace(/[^0-9]/g, ''))}
          keyboardType="number-pad"
          maxLength={6}
          style={[styles.wideQty, errors?.quantity ? styles.compactInputError : null]}
        />
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={s.increase}
          onPress={() => onStep(1)}
          style={styles.wideStep}
        >
          <Icon name="plus" size={16} colour={colours.primary} />
        </Pressable>
        <Pressable accessibilityRole="button" onPress={onToggle} style={styles.wideAmount}>
          <Body style={styles.lineName} numberOfLines={1}>
            {formatPaise(amount)}
          </Body>
        </Pressable>
      </View>
      {errors?.quantity ? <Small style={styles.errorText}>{errors.quantity}</Small> : null}
      {expanded ? (
        <View style={styles.wideDetail}>
          <View style={styles.wideDetailRow}>
            <Small style={styles.muted}>{s.rateLabel}</Small>
            <View style={[styles.wideRate, errors?.rate ? styles.compactInputError : null]}>
              <Small style={styles.muted}>₹</Small>
              <TextInput
                accessibilityLabel={`${s.rateLabel} ${line.name}`}
                value={line.rate}
                onChangeText={(text) => onRate(text.replace(/[^0-9.]/g, ''))}
                keyboardType="decimal-pad"
                maxLength={11}
                style={styles.compactRateInput}
              />
            </View>
            <View style={styles.flex} />
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={s.removeItem}
              onPress={onRemove}
              hitSlop={{ top: 8, bottom: 8, left: 8, right: 8 }}
              style={styles.compactRemove}
            >
              <Icon name="delete" size={18} colour={colours.danger} />
              <Small style={styles.removeText}>{s.removeItem}</Small>
            </Pressable>
          </View>
          {errors?.rate ? <Small style={styles.errorText}>{errors.rate}</Small> : null}
          {onNote ? (
            <TextInput
              accessibilityLabel={`${s.noteLabel} ${line.name}`}
              value={line.note ?? ''}
              onChangeText={onNote}
              placeholder={s.addNote}
              placeholderTextColor={colours.muted}
              maxLength={120}
              style={styles.noteInput}
            />
          ) : null}
        </View>
      ) : null}
    </View>
  );
}

export function LineCard({
  line,
  amount,
  errors,
  onRate,
  onQuantity,
  onStep,
  onRemove,
  onNote,
}: {
  line: InvoiceLineDraft;
  amount: number;
  errors?: { quantity?: string; rate?: string };
  onRate: (value: string) => void;
  onQuantity: (value: string) => void;
  onStep: (delta: number) => void;
  onRemove: () => void;
  /** New order only: when given, the card offers an optional note, collapsed until tapped. */
  onNote?: (value: string) => void;
}) {
  const [noteOpen, setNoteOpen] = useState(false);
  return (
    <View style={styles.compact}>
      <Body style={styles.lineName} numberOfLines={1}>
        {line.name}
      </Body>
      <View style={styles.compactBlock}>
        <Small style={styles.compactLabel}>{s.quantityLabel}</Small>
        <View style={styles.compactControls}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={s.decrease}
            onPress={() => onStep(-1)}
            style={styles.compactStep}
          >
            <Icon name="minus" size={18} colour={colours.primary} />
          </Pressable>
          <TextInput
            accessibilityLabel={`${s.quantityLabel} ${line.name}`}
            value={line.quantity}
            onChangeText={(text) => onQuantity(text.replace(/[^0-9]/g, ''))}
            keyboardType="number-pad"
            maxLength={6}
            style={[styles.compactQty, errors?.quantity ? styles.compactInputError : null]}
          />
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={s.increase}
            onPress={() => onStep(1)}
            style={styles.compactStep}
          >
            <Icon name="plus" size={18} colour={colours.primary} />
          </Pressable>
        </View>
        {errors?.quantity ? <Small style={styles.errorText}>{errors.quantity}</Small> : null}
      </View>
      <View style={styles.compactBlock}>
        <Small style={styles.compactLabel}>{s.rateLabel}</Small>
        <View style={[styles.compactRate, errors?.rate ? styles.compactInputError : null]}>
          <Small style={styles.muted}>₹</Small>
          <TextInput
            accessibilityLabel={`${s.rateLabel} ${line.name}`}
            value={line.rate}
            onChangeText={(text) => onRate(text.replace(/[^0-9.]/g, ''))}
            keyboardType="decimal-pad"
            maxLength={11}
            style={styles.compactRateInput}
          />
        </View>
        {errors?.rate ? <Small style={styles.errorText}>{errors.rate}</Small> : null}
      </View>
      <View style={styles.compactBottom}>
        <Small style={styles.muted}>{s.lineAmount}</Small>
        <Body style={[styles.lineName, styles.flex]}>{formatPaise(amount)}</Body>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={s.removeItem}
          onPress={onRemove}
          hitSlop={{ top: 8, bottom: 8, left: 8, right: 8 }}
          style={styles.compactRemove}
        >
          <Icon name="delete" size={18} colour={colours.danger} />
          <Small style={styles.removeText}>{s.removeItem}</Small>
        </Pressable>
      </View>
      {onNote ? (
        noteOpen || (line.note ?? '') !== '' ? (
          <TextInput
            accessibilityLabel={`${s.noteLabel} ${line.name}`}
            value={line.note ?? ''}
            onChangeText={onNote}
            placeholder={s.notePlaceholder}
            placeholderTextColor={colours.muted}
            maxLength={120}
            style={styles.noteInput}
          />
        ) : (
          <Pressable
            accessibilityRole="button"
            onPress={() => setNoteOpen(true)}
            style={styles.noteLink}
          >
            <Small style={styles.linkText}>{s.addNote}</Small>
          </Pressable>
        )
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  noteLink: { minHeight: 32, justifyContent: 'center', alignSelf: 'flex-start' },
  noteInput: {
    height: 40,
    paddingHorizontal: spacing.sm,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    color: colours.text,
    fontFamily: fonts.body,
    fontSize: type.md,
    backgroundColor: colours.card,
  },
  muted: { color: colours.muted },
  linkBtn: {
    minHeight: MIN_TOUCH_TARGET,
    minWidth: MIN_TOUCH_TARGET,
    justifyContent: 'center',
    alignSelf: 'flex-start',
  },
  linkText: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  flex: { flex: 1, minWidth: 0 },
  errorText: { color: colours.danger, fontFamily: fonts.bodyExtraBold },
  lineName: { fontFamily: fonts.bodyExtraBold },
  removeText: { color: colours.danger, fontFamily: fonts.bodyExtraBold },
  compact: {
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    padding: spacing.md,
    gap: spacing.sm,
    backgroundColor: colours.card,
  },
  wideRow: {
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    paddingHorizontal: spacing.sm,
    paddingVertical: spacing.xs,
    gap: spacing.xs,
    backgroundColor: colours.card,
  },
  wideRowOpen: { borderColor: colours.primary },
  wideRowTop: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs, minHeight: 40 },
  wideName: { flex: 1, minWidth: 0, justifyContent: 'center', minHeight: 40 },
  wideStep: {
    width: 32,
    height: 32,
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
    alignItems: 'center',
    justifyContent: 'center',
  },
  wideQty: {
    width: 44,
    height: 32,
    textAlign: 'center',
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    color: colours.text,
    fontFamily: fonts.bodyExtraBold,
    fontSize: type.sm,
    backgroundColor: colours.card,
    padding: 0,
  },
  wideAmount: { minWidth: 64, alignItems: 'flex-end', justifyContent: 'center', minHeight: 40 },
  wideDetail: { gap: spacing.xs, paddingBottom: spacing.xs },
  wideDetailRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  wideRate: {
    width: 110,
    height: 36,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
    paddingHorizontal: spacing.sm,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    backgroundColor: colours.card,
  },
  compactBlock: { gap: 0 },
  compactLabel: { color: colours.muted, fontSize: type.xs, lineHeight: 13 },
  compactControls: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  compactStep: {
    width: 40,
    height: 40,
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
    alignItems: 'center',
    justifyContent: 'center',
  },
  compactQty: {
    width: 64,
    height: 40,
    textAlign: 'center',
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    color: colours.text,
    fontFamily: fonts.bodyExtraBold,
    fontSize: type.md,
    backgroundColor: colours.card,
    padding: 0,
  },
  compactRate: {
    height: 40,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
    paddingHorizontal: spacing.sm,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    backgroundColor: colours.card,
  },
  compactRateInput: {
    flex: 1,
    minWidth: 0,
    height: 36,
    color: colours.text,
    fontFamily: fonts.bodyExtraBold,
    fontSize: type.md,
    padding: 0,
  },
  compactInputError: { borderColor: colours.danger },
  compactBottom: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, height: 24 },
  compactRemove: {
    height: 24,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
    paddingLeft: spacing.sm,
  },
  totals: { gap: spacing.xs },
  totalRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: spacing.sm,
  },
  totalValue: { fontFamily: fonts.headingBold, fontSize: type.lg },
  summaryRow: { gap: 2 },
  summaryValue: { flexDirection: 'row', alignItems: 'center', gap: spacing.md, flexWrap: 'wrap' },
});
