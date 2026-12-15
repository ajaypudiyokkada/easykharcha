import React, { useEffect, useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { CANCEL_REASONS, type CancelReason } from '../api/orders';
import { formatSoldQty } from '../format';
import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Banner, Body, Button, Icon, Sheet, Small, TextField } from '../ui';
import { MIN_TOUCH_TARGET } from '../ui/constants';

const s = strings.openOrder;

export type CancelChoice = { reason: CancelReason; note: string; quantity: number | null };

type Props = {
  visible: boolean;
  title: string;
  body?: string;
  /** Set for one item: how many can be cancelled (the sheet then asks how many). */
  maxQuantity?: number | null;
  confirmLabel: string;
  onClose: () => void;
  /** Resolves to null when it worked, or a sentence to show. */
  onConfirm: (choice: CancelChoice) => Promise<string | null>;
};

/** One sheet for "Cancel item" (with a quantity, so it can also reduce) and "Cancel order": a reason
 * from the short list, a few words for "Other", then Confirm. */
export function CancelSheet({
  visible,
  title,
  body,
  maxQuantity = null,
  confirmLabel,
  onClose,
  onConfirm,
}: Props) {
  const [reason, setReason] = useState<CancelReason | null>(null);
  const [note, setNote] = useState('');
  const [quantity, setQuantity] = useState(1);
  const [error, setError] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!visible) return;
    setReason(null);
    setNote('');
    // Reducing starts at one unit; cancelling the whole line is a few taps on the stepper.
    setQuantity(1);
    setError(null);
  }, [visible, maxQuantity]);

  async function confirm() {
    if (reason === null) {
      setError(s.reasonRequired);
      return;
    }
    if (reason === 'other' && note.trim() === '') {
      setError(s.noteRequired);
      return;
    }
    setSaving(true);
    setError(null);
    const failed = await onConfirm({
      reason,
      note: note.trim(),
      quantity: maxQuantity === null ? null : quantity,
    });
    setSaving(false);
    if (failed) setError(failed);
  }

  return (
    <Sheet visible={visible} onClose={onClose} title={title}>
      <View style={styles.gap}>
        {body ? <Body style={styles.muted}>{body}</Body> : null}
        {maxQuantity !== null && maxQuantity > 1 ? (
          <View style={styles.gap}>
            <Small style={styles.muted}>{s.howMany}</Small>
            <View style={styles.stepper}>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="Fewer"
                onPress={() => setQuantity((q) => Math.max(1, q - 1))}
                style={styles.stepBtn}
              >
                <Icon name="minus" size={20} colour={colours.text} />
              </Pressable>
              <Body style={styles.qty}>{formatSoldQty(quantity)}</Body>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel="More"
                onPress={() => setQuantity((q) => Math.min(maxQuantity, q + 1))}
                style={styles.stepBtn}
              >
                <Icon name="plus" size={20} colour={colours.text} />
              </Pressable>
            </View>
          </View>
        ) : null}
        <Small style={styles.muted}>{s.reasonLabel}</Small>
        <View style={styles.chips}>
          {CANCEL_REASONS.map((value) => (
            <Pressable
              key={value}
              accessibilityRole="radio"
              accessibilityState={{ checked: reason === value }}
              onPress={() => {
                setReason(value);
                setError(null);
              }}
              style={[styles.chip, reason === value ? styles.chipOn : null]}
            >
              <Small style={reason === value ? styles.chipTextOn : styles.chipText}>
                {s.reasons[value]}
              </Small>
            </Pressable>
          ))}
        </View>
        {reason === 'other' ? (
          <TextField
            label={s.otherNote}
            value={note}
            onChangeText={(text) => setNote(text.slice(0, 120))}
            maxLength={120}
          />
        ) : null}
        {error ? <Banner kind="error">{error}</Banner> : null}
        <Button label={confirmLabel} variant="primary" onPress={confirm} loading={saving} />
        <Button label={s.keep} variant="secondary" onPress={onClose} disabled={saving} />
      </View>
    </Sheet>
  );
}

const styles = StyleSheet.create({
  gap: { gap: spacing.sm },
  muted: { color: colours.muted },
  stepper: { flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  stepBtn: {
    width: MIN_TOUCH_TARGET,
    height: MIN_TOUCH_TARGET,
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.pill,
  },
  qty: { fontFamily: fonts.bodyExtraBold, minWidth: 32, textAlign: 'center' },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  chip: {
    minHeight: MIN_TOUCH_TARGET,
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.pill,
    backgroundColor: colours.card,
  },
  chipOn: { borderColor: colours.primary, backgroundColor: colours.mint },
  chipText: { color: colours.text },
  chipTextOn: { color: colours.text, fontFamily: fonts.bodyExtraBold },
});
