import React, { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import type { PaymentModeKey } from '../api/invoices';
import { strings } from '../strings';
import { colours, fonts, radii, spacing, type } from '../theme/tokens';
import { Body, Button, Small, TextField } from '../ui';
import { MIN_TOUCH_TARGET } from '../ui/constants';
import { formatPaise } from './money';
import {
  addLine,
  changePaise,
  extraAsChange,
  extraAsTip,
  extraPaise,
  isFullyPaid,
  lineExtraAsTip,
  linePaise,
  paidPaise,
  paise,
  PAYER_MAX,
  QUICK_NOTES,
  quickReceived,
  receivedShort,
  removeLine,
  SPLIT_MAX,
  SPLIT_MIN,
  splitEqually,
  stillPaise,
  toText,
  type PayLine,
  type SplitErrors,
  type SplitPayment,
  type TipMode,
} from './splitPayment';
import { ProofField } from './ProofField';

const s = strings.invoice.payment;
const sp = s.split;
const MODES: PaymentModeKey[] = ['cash', 'upi', 'card', 'bank_transfer'];
const TIP_MODES: TipMode[] = ['cash', 'upi'];

/** The payment card of Take payment / Review invoice: one card per payment line (mode, amount for the
 * bill, who paid, and for cash the cash received with quick buttons and the change to return), a
 * summary (bill total, paid, still to pay), a way to resolve extra money paid, and the tip. All the
 * maths is in paymentLines.ts; this only draws it. */
export function PaymentLines({
  totalPaise,
  value,
  onChange,
  errors,
  proofRequired,
  allowBalance = false,
  recordOnly = false,
  twoPerRow = false,
}: {
  totalPaise: number;
  value: SplitPayment;
  onChange: (next: SplitPayment) => void;
  errors?: SplitErrors;
  /** The Owner's require_payment_proof setting: shows the proof section on non-cash lines. */
  proofRequired?: boolean;
  /** Step P2: the bill may be saved part paid: the rest is shown as a balance due (amber) and the
   * amount of a single line can be lowered. */
  allowBalance?: boolean;
  /** Record payment on an invoice: one payment, no splitting, no tip. */
  recordOnly?: boolean;
  /** Step L2: on a desktop side panel the short fields (amount, who paid, received) sit two per
   * row and the two buttons below wrap to their own rows rather than breaking their labels. */
  twoPerRow?: boolean;
}) {
  const [splitOpen, setSplitOpen] = useState(false);
  // Digital lines: which ones have the optional Received field open ("+ Customer paid more?").
  const [receivedOpen, setReceivedOpen] = useState<Record<string, boolean>>({});
  const many = value.lines.length > 1;
  const extra = extraPaise(totalPaise, value);
  const still = stillPaise(totalPaise, value);
  const canReturn = extra > 0 && extraAsChange(totalPaise, value) !== null;

  function patchLine(key: string, patch: Partial<PayLine>) {
    onChange({
      ...value,
      lines: value.lines.map((line) => (line.key === key ? { ...line, ...patch } : line)),
    });
  }

  function chooseMode(line: PayLine, mode: PaymentModeKey) {
    // Cash needs no proof and a digital mode has no cash received: each is dropped on a change.
    patchLine(line.key, {
      mode,
      proofId: mode === 'cash' ? null : line.proofId,
      // The amount received is kept while the mode stays the same; a real change of mode clears
      // it unless the new mode is cash.
      received: mode === line.mode || mode === 'cash' ? line.received : '',
      returned: false,
    });
  }

  // Plain functions, not components: a component defined here would remount (and drop focus from)
  // its text fields on every keystroke.
  const cell = (node: React.ReactNode) =>
    twoPerRow ? <View style={styles.half}>{node}</View> : node;
  const fieldsRow = (nodes: React.ReactNode) =>
    twoPerRow ? <View style={styles.fieldsRow}>{nodes}</View> : <>{nodes}</>;

  return (
    <View style={styles.stack}>
      {value.lines.map((line, index) => {
        const row = errors?.lines[line.key];
        const change = changePaise(line);
        return (
          <View key={line.key} style={styles.lineCard}>
            <View style={styles.lineTop}>
              <Body style={styles.bold}>{sp.paymentN(index + 1)}</Body>
              {many ? (
                <Pressable
                  accessibilityRole="button"
                  accessibilityLabel={`${sp.removeLine} ${sp.paymentN(index + 1)}`}
                  onPress={() => onChange(removeLine(totalPaise, value, line.key))}
                  style={styles.link}
                >
                  <Small style={styles.removeText}>{sp.removeLine}</Small>
                </Pressable>
              ) : null}
            </View>

            <View style={styles.chips}>
              {MODES.map((mode) => (
                <Chip
                  key={mode}
                  label={s.modes[mode]}
                  active={line.mode === mode}
                  onPress={() => chooseMode(line, mode)}
                />
              ))}
            </View>
            {row?.mode ? <Small style={styles.error}>{row.mode}</Small> : null}

            {fieldsRow(
              <>
                {cell(
                  <>
                    {many || allowBalance ? (
                      <TextField
                        label={sp.amountLabel}
                        accessibilityLabel={`${sp.amountLabel} ${index + 1}`}
                        value={line.amount}
                        onChangeText={(text) => patchLine(line.key, { amount: cleanMoney(text) })}
                        keyboardType="decimal-pad"
                        error={row?.amount}
                      />
                    ) : (
                      <View style={styles.singleAmount}>
                        <Small style={styles.muted}>{sp.amountLabel}</Small>
                        <Body style={styles.bold}>{formatPaise(linePaise(line))}</Body>
                      </View>
                    )}
                  </>,
                )}
                {cell(
                  <TextField
                    label={sp.payerLabel}
                    accessibilityLabel={`${sp.payerLabel} ${index + 1}`}
                    value={line.payer}
                    onChangeText={(text) =>
                      patchLine(line.key, { payer: text.slice(0, PAYER_MAX) })
                    }
                    placeholder={sp.payerPlaceholder}
                    maxLength={PAYER_MAX}
                    error={row?.payer}
                  />,
                )}
              </>,
            )}

            {line.mode === 'cash' ? (
              <View style={styles.stack}>
                <TextField
                  label={sp.receivedLabel}
                  accessibilityLabel={`${sp.receivedLabel} ${index + 1}`}
                  value={line.received}
                  onChangeText={(text) =>
                    patchLine(line.key, { received: cleanMoney(text), returned: false })
                  }
                  keyboardType="decimal-pad"
                  error={
                    row?.received ?? (receivedShort(line) ? sp.errors.receivedLess : undefined)
                  }
                />
                <View style={styles.chips}>
                  <Chip
                    label={sp.exact}
                    active={false}
                    onPress={() =>
                      patchLine(line.key, {
                        received: toText(quickReceived(linePaise(line), 'exact')),
                      })
                    }
                  />
                  {QUICK_NOTES.map((note) => (
                    <Chip
                      key={note}
                      label={sp.note(note)}
                      active={false}
                      onPress={() =>
                        patchLine(line.key, {
                          received: toText(quickReceived(linePaise(line), note)),
                        })
                      }
                    />
                  ))}
                </View>
                {change > 0 ? (
                  <Body style={styles.change} accessibilityLiveRegion="polite">
                    {sp.changeToReturn(formatPaise(change))}
                  </Body>
                ) : null}
              </View>
            ) : null}

            {line.mode !== 'cash' && line.mode !== '' ? (
              <View style={styles.stack}>
                {line.received.trim() !== '' || receivedOpen[line.key] ? (
                  <TextField
                    label={sp.receivedDigitalLabel}
                    accessibilityLabel={`${sp.receivedDigitalLabel} ${index + 1}`}
                    value={line.received}
                    onChangeText={(text) =>
                      patchLine(line.key, { received: cleanMoney(text), returned: false })
                    }
                    keyboardType="decimal-pad"
                    error={
                      row?.received ?? (receivedShort(line) ? sp.errors.receivedLess : undefined)
                    }
                  />
                ) : (
                  <Pressable
                    accessibilityRole="button"
                    onPress={() => setReceivedOpen((open) => ({ ...open, [line.key]: true }))}
                    style={styles.link}
                  >
                    <Small style={styles.linkText}>{sp.customerPaidMore}</Small>
                  </Pressable>
                )}
                {change > 0 && !line.returned ? (
                  <View style={styles.extraBox}>
                    <Body style={styles.bold}>{sp.extraTitle(formatPaise(change))}</Body>
                    <View style={styles.buttonsRow}>
                      <View style={twoPerRow ? styles.btnCell : styles.flex}>
                        <Button
                          label={sp.extraTip}
                          variant="secondary"
                          onPress={() => onChange(lineExtraAsTip(value, line.key))}
                        />
                      </View>
                      <View style={twoPerRow ? styles.btnCell : styles.flex}>
                        <Button
                          label={sp.extraReturn}
                          variant="secondary"
                          onPress={() => patchLine(line.key, { returned: true })}
                        />
                      </View>
                    </View>
                  </View>
                ) : null}
                {change > 0 && line.returned ? (
                  <>
                    <Body style={styles.change} accessibilityLiveRegion="polite">
                      {sp.changeToReturn(formatPaise(change))}
                    </Body>
                    <Small style={styles.muted}>
                      {sp.changeFromDrawer(formatPaise(paise(line.received)))}
                    </Small>
                  </>
                ) : null}
              </View>
            ) : null}

            {proofRequired && line.mode !== '' && line.mode !== 'cash' ? (
              <ProofField
                proofId={line.proofId}
                onChange={(proofId) => patchLine(line.key, { proofId })}
                label={sp.attachProof}
                error={row?.proof}
              />
            ) : null}
          </View>
        );
      })}

      {recordOnly ? null : (
        <View style={styles.buttonsRow}>
          <View style={twoPerRow ? styles.btnCell : styles.flex}>
            <Button
              label={sp.addAnother}
              variant="secondary"
              onPress={() => onChange(addLine(totalPaise, value))}
            />
          </View>
          <View style={twoPerRow ? styles.btnCell : styles.flex}>
            <Button
              label={`${sp.splitEqually}…`}
              variant="secondary"
              onPress={() => setSplitOpen((open) => !open)}
            />
          </View>
        </View>
      )}
      {splitOpen && !recordOnly ? (
        <View style={styles.chips}>
          {Array.from({ length: SPLIT_MAX - SPLIT_MIN + 1 }, (_, i) => SPLIT_MIN + i).map((n) => (
            <Chip
              key={n}
              label={String(n)}
              active={value.lines.length === n && value.lines[0]?.payer === sp.personN(1)}
              accessibilityLabel={`${sp.splitEqually} ${sp.splitPeople(n)}`}
              onPress={() => {
                onChange({ ...splitEqually(totalPaise, n, sp.personN), tip: value.tip });
                setSplitOpen(false);
              }}
            />
          ))}
        </View>
      ) : null}

      <View style={styles.summary}>
        <SummaryRow label={sp.billTotal} value={formatPaise(totalPaise)} />
        <SummaryRow label={sp.paid} value={formatPaise(paidPaise(value))} />
        {isFullyPaid(totalPaise, value) ? (
          <Body style={styles.fully}>{sp.fullyPaid}</Body>
        ) : still > 0 ? (
          <Body style={styles.still}>
            {allowBalance ? sp.balanceDue(formatPaise(still)) : sp.stillToPay(formatPaise(still))}
          </Body>
        ) : null}
      </View>

      {extra > 0 ? (
        <View style={styles.extraBox}>
          <Body style={styles.bold}>{sp.extraTitle(formatPaise(extra))}</Body>
          <View style={styles.buttonsRow}>
            <View style={twoPerRow ? styles.btnCell : styles.flex}>
              <Button
                label={sp.extraTip}
                variant="secondary"
                onPress={() => onChange(extraAsTip(totalPaise, value))}
              />
            </View>
            <View style={twoPerRow ? styles.btnCell : styles.flex}>
              <Button
                label={sp.extraReturn}
                variant="secondary"
                disabled={!canReturn}
                onPress={() => {
                  const next = extraAsChange(totalPaise, value);
                  if (next) onChange(next);
                }}
              />
            </View>
          </View>
          {!canReturn ? <Small style={styles.muted}>{sp.extraReturnUnavailable}</Small> : null}
        </View>
      ) : null}

      {recordOnly ? null : <TipCard value={value} onChange={onChange} />}
      {errors?.total && extra === 0 && still === 0 ? (
        <Small style={styles.error}>{errors.total}</Small>
      ) : null}
    </View>
  );
}

function TipCard({
  value,
  onChange,
}: {
  value: SplitPayment;
  onChange: (next: SplitPayment) => void;
}) {
  if (!value.tip) {
    return (
      <Button
        label={sp.addTip}
        variant="link"
        onPress={() => onChange({ ...value, tip: { amount: '', mode: 'cash' } })}
      />
    );
  }
  const tip = value.tip;
  return (
    <View style={styles.lineCard}>
      <View style={styles.lineTop}>
        <Body style={styles.bold}>{sp.tipHeading}</Body>
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={sp.removeTip}
          onPress={() => onChange({ ...value, tip: null })}
          style={styles.link}
        >
          <Small style={styles.removeText}>{sp.removeTip}</Small>
        </Pressable>
      </View>
      <TextField
        label={sp.tipAmount}
        value={tip.amount}
        onChangeText={(text) => onChange({ ...value, tip: { ...tip, amount: cleanMoney(text) } })}
        keyboardType="decimal-pad"
      />
      <View style={styles.chips}>
        {TIP_MODES.map((mode) => (
          <Chip
            key={mode}
            label={sp.tipModes[mode]}
            active={tip.mode === mode}
            onPress={() => onChange({ ...value, tip: { ...tip, mode } })}
          />
        ))}
      </View>
      <Small style={styles.muted}>{sp.tipNote}</Small>
    </View>
  );
}

function SummaryRow({ label, value }: { label: string; value: string }) {
  return (
    <View style={styles.summaryRow}>
      <Small style={styles.muted}>{label}</Small>
      <Body style={styles.bold}>{value}</Body>
    </View>
  );
}

function Chip({
  label,
  active,
  onPress,
  accessibilityLabel,
}: {
  label: string;
  active: boolean;
  onPress: () => void;
  accessibilityLabel?: string;
}) {
  return (
    <Pressable
      accessibilityRole="radio"
      accessibilityLabel={accessibilityLabel ?? label}
      accessibilityState={{ checked: active }}
      onPress={onPress}
      style={[styles.chip, active ? styles.chipActive : null]}
    >
      <Small style={active ? styles.chipTextActive : styles.chipText}>{label}</Small>
    </Pressable>
  );
}

/** Digits and one decimal point, at most two decimals, while typing. */
function cleanMoney(text: string): string {
  const cleaned = text.replace(/[^0-9.]/g, '');
  const [whole, ...rest] = cleaned.split('.');
  return rest.length > 0 ? `${whole}.${rest.join('').slice(0, 2)}` : whole;
}

const styles = StyleSheet.create({
  stack: { gap: spacing.sm },
  flex: { flex: 1, minWidth: 0 },
  lineCard: {
    gap: spacing.sm,
    padding: spacing.md,
    borderRadius: radii.md,
    borderWidth: 2,
    borderColor: colours.mint,
    backgroundColor: colours.card,
  },
  lineTop: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  chip: {
    minHeight: MIN_TOUCH_TARGET,
    paddingHorizontal: spacing.lg,
    justifyContent: 'center',
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
  },
  chipActive: { backgroundColor: colours.primary },
  chipText: { color: colours.text, fontFamily: fonts.bodyExtraBold },
  chipTextActive: { color: colours.card, fontFamily: fonts.bodyExtraBold },
  bold: { fontFamily: fonts.bodyExtraBold, color: colours.text },
  muted: { color: colours.muted },
  error: { color: colours.danger, fontFamily: fonts.bodyExtraBold },
  link: { minHeight: MIN_TOUCH_TARGET, minWidth: MIN_TOUCH_TARGET, justifyContent: 'center' },
  removeText: { color: colours.danger, fontFamily: fonts.bodyExtraBold },
  linkText: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  singleAmount: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  change: { fontFamily: fonts.headingBold, fontSize: type.xl, color: colours.success },
  buttonsRow: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  fieldsRow: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  btnCell: { flexGrow: 1, flexBasis: 150, minWidth: 150 },
  half: { flexGrow: 1, flexBasis: 130, minWidth: 130 },
  summary: {
    gap: spacing.xs,
    padding: spacing.md,
    borderRadius: radii.md,
    backgroundColor: colours.mint,
  },
  summaryRow: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  fully: { fontFamily: fonts.bodyExtraBold, color: colours.success },
  still: { fontFamily: fonts.bodyExtraBold, color: colours.warning },
  extraBox: {
    gap: spacing.sm,
    padding: spacing.md,
    borderRadius: radii.md,
    borderWidth: 2,
    borderColor: colours.warning,
    backgroundColor: colours.card,
  },
});
