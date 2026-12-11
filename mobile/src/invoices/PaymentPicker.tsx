import React from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import type { PaymentModeKey } from '../api/invoices';
import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Small } from '../ui';
import { PaymentLines } from './PaymentLines';
import type { SplitErrors, SplitPayment } from './splitPayment';
import { ProofField } from './ProofField';

const s = strings.invoice.payment;

export const PAYMENT_MODES: PaymentModeKey[] = ['cash', 'upi', 'card', 'bank_transfer'];

export type PaymentValue = {
  paid: boolean;
  mode: PaymentModeKey | '';
  /** The id of an already-uploaded proof photo (the only thing kept in a saved draft). */
  proofId: number | null;
};

export const UNPAID: PaymentValue = { paid: false, mode: '', proofId: null };

/** "Cash", "UPI"..., and "Split" for a bill paid in more than one way. */
export function modeLabel(mode: string): string {
  if (mode === 'split') return s.split.detail.mixed;
  return s.modes[mode as PaymentModeKey] ?? mode;
}

type Props = {
  value: PaymentValue;
  onChange: (next: PaymentValue) => void;
  /** The create form offers Unpaid/Paid; the "Mark as paid" sheet only ever pays. */
  allowUnpaid: boolean;
  modeError?: string;
  proofError?: string;
  /** The Owner's require_payment_proof setting: only changes the label; the server enforces it. */
  proofRequired?: boolean;
  /** Step P1: when given, "Paid" shows one card per payment line (split payment, cash received and
   * change, tip) instead of a single mode. The other places that mark a bill paid keep the single
   * mode. */
  split?: {
    totalPaise: number;
    value: SplitPayment;
    onChange: (next: SplitPayment) => void;
    errors?: SplitErrors;
    /** The bill may be saved part paid (Create invoice). */
    allowBalance?: boolean;
    /** Record payment: one payment, no splitting, no tip. */
    recordOnly?: boolean;
    /** Step L2: short fields sit two per row (desktop side panels). */
    twoPerRow?: boolean;
  };
};

/** Payment status chips (optional), then either the payment lines (with `split`) or one mode chip row
 * and, for any non-cash mode, the proof photo. Shared by the New order / Create invoice forms and the
 * "Mark as paid" sheet so the places can't drift apart. Switching to Cash or Unpaid clears the chosen
 * proof. */
export function PaymentPicker({
  value,
  onChange,
  allowUnpaid,
  modeError,
  proofError,
  proofRequired,
  split,
}: Props) {
  // The proof section exists only while the Owner's require_payment_proof setting is ON. While the
  // setting loads, or if it failed to load, it counts as OFF and nothing blocks continuing.
  const needsProof =
    proofRequired === true && value.paid && value.mode !== '' && value.mode !== 'cash';

  function choosePaid(paid: boolean) {
    onChange(paid ? { ...value, paid: true } : UNPAID);
  }

  function chooseMode(mode: PaymentModeKey) {
    // Cash needs no proof, so a photo chosen under another mode is dropped.
    onChange({ paid: true, mode, proofId: mode === 'cash' ? null : value.proofId });
  }

  return (
    <View style={styles.stack}>
      {allowUnpaid ? (
        <View style={styles.chips}>
          <Chip label={s.unpaid} active={!value.paid} onPress={() => choosePaid(false)} />
          <Chip label={s.paid} active={value.paid} onPress={() => choosePaid(true)} />
        </View>
      ) : null}

      {value.paid && split ? (
        <PaymentLines
          totalPaise={split.totalPaise}
          value={split.value}
          onChange={split.onChange}
          errors={split.errors}
          proofRequired={proofRequired}
          allowBalance={split.allowBalance}
          recordOnly={split.recordOnly}
          twoPerRow={split.twoPerRow}
        />
      ) : null}

      {value.paid && !split ? (
        <View style={styles.stack}>
          <Small style={styles.label}>{s.modeLabel}</Small>
          <View style={styles.chips}>
            {PAYMENT_MODES.map((mode) => (
              <Chip
                key={mode}
                label={s.modes[mode]}
                active={value.mode === mode}
                onPress={() => chooseMode(mode)}
              />
            ))}
          </View>
          {modeError ? <Small style={styles.error}>{modeError}</Small> : null}
        </View>
      ) : null}

      {needsProof && !split ? (
        <ProofField
          proofId={value.proofId}
          onChange={(proofId) => onChange({ ...value, paid: true, proofId })}
          label={proofRequired ? s.proofLabelRequired : s.proofLabel}
          error={proofError}
        />
      ) : null}
    </View>
  );
}

function Chip({ label, active, onPress }: { label: string; active: boolean; onPress: () => void }) {
  return (
    <Pressable
      accessibilityRole="radio"
      accessibilityState={{ checked: active }}
      onPress={onPress}
      style={[styles.chip, active ? styles.chipActive : null]}
    >
      <Small style={active ? styles.chipTextActive : styles.chipText}>{label}</Small>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  stack: { gap: spacing.sm },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  chip: {
    minHeight: 44,
    paddingHorizontal: spacing.lg,
    justifyContent: 'center',
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
  },
  chipActive: { backgroundColor: colours.primary },
  chipText: { color: colours.text, fontFamily: fonts.bodyExtraBold },
  chipTextActive: { color: colours.card, fontFamily: fonts.bodyExtraBold },
  label: { fontFamily: fonts.bodyExtraBold, color: colours.text },
  error: { color: colours.danger, fontFamily: fonts.bodyExtraBold },
});
