import React, { useState } from 'react';
import { StyleSheet, View } from 'react-native';

import { ApiError } from '../api/client';
import type { TabDetail } from '../api/tabs';
import { useAuth } from '../auth/AuthContext';
import { formatRupees } from '../format';
import { ProofField } from '../invoices/ProofField';
import { strings } from '../strings';
import { spacing } from '../theme/tokens';
import { Banner, Button, Sheet, Small, TextField } from '../ui';
import { ChoiceChips } from './Chips';

const s = strings.tabs;
type Mode = 'cash' | 'upi' | 'card' | 'bank_transfer';
const MODES: { value: Mode; label: string }[] = [
  { value: 'cash', label: strings.invoice.payment.modes.cash },
  { value: 'upi', label: strings.invoice.payment.modes.upi },
  { value: 'card', label: strings.invoice.payment.modes.card },
  { value: 'bank_transfer', label: strings.invoice.payment.modes.bank_transfer },
];

/** Settle full (amount locked to the balance) or Pay part (more than 0, less than the balance).
 * Cash needs nothing more; other modes need a reference number and a proof photo, and Complete stays
 * disabled until they are filled. */
export function TabPaymentSheet({
  tab,
  full,
  onClose,
  onPaid,
}: {
  tab: TabDetail;
  full: boolean;
  onClose: () => void;
  onPaid: (updated: TabDetail, amount: string, mode: string) => void;
}) {
  const { authedFetch, businesses } = useAuth();
  const businessId = businesses[0]?.id;
  const [mode, setMode] = useState<Mode>('cash');
  const [amount, setAmount] = useState(full ? tab.balance : '');
  const [reference, setReference] = useState('');
  const [proofId, setProofId] = useState<number | null>(null);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const balance = Number(tab.balance);
  const typed = Number(amount);
  const amountOk = full
    ? true
    : amount.trim() !== '' && Number.isFinite(typed) && typed > 0 && typed < balance;
  const nonCash = mode !== 'cash';
  const ready = amountOk && (!nonCash || (reference.trim() !== '' && proofId !== null));

  async function complete() {
    if (!businessId || !ready || saving) return;
    setSaving(true);
    setError(null);
    const sent = full ? tab.balance : amount.trim();
    try {
      const updated = await authedFetch<TabDetail>(
        `/businesses/${businessId}/tabs/${tab.id}/payments/`,
        {
          method: 'POST',
          body: {
            mode,
            amount: sent,
            ...(nonCash ? { reference: reference.trim(), proof_id: proofId } : {}),
          },
        },
      );
      onPaid(updated, sent, mode);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : strings.tabs.loadFailed);
    } finally {
      setSaving(false);
    }
  }

  return (
    <Sheet visible onClose={onClose} title={s.payTitle}>
      <View style={styles.stack}>
        <Small>{s.howPaid}</Small>
        <ChoiceChips
          options={MODES}
          value={mode}
          onChange={(next) => {
            setMode(next);
            if (next === 'cash') setProofId(null);
          }}
        />
        <TextField
          label={s.amount}
          value={full ? formatRupees(tab.balance) : amount}
          onChangeText={setAmount}
          keyboardType="decimal-pad"
          editable={!full}
          hint={full ? undefined : s.partRange(formatRupees(tab.balance))}
        />
        {nonCash ? (
          <>
            <TextField
              label={s.reference}
              value={reference}
              onChangeText={setReference}
              maxLength={60}
            />
            <ProofField proofId={proofId} onChange={setProofId} label={s.proof} />
          </>
        ) : null}
        {error ? <Banner kind="error">{error}</Banner> : null}
        <Button
          label={saving ? s.completing : s.complete}
          onPress={complete}
          disabled={!ready || saving}
        />
      </View>
    </Sheet>
  );
}

const styles = StyleSheet.create({ stack: { gap: spacing.md } });
