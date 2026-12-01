import React, { useRef, useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { ApiError } from '../api/client';
import type { Invoice } from '../api/invoices';
import { useAuth } from '../auth/AuthContext';
import { pickFiles } from '../forms/filePicker';
import { resizeImageForUpload, validateImageType } from '../forms/menuFileValidation';
import { strings } from '../strings';
import { colours, fonts } from '../theme/tokens';
import { Small } from '../ui';
import { refusalMessage } from './refusal';

const s = strings.invoice.payment;

/** Step 95: a small, passive text action on a paid non-cash invoice that has no proof photo. Picks a
 * photo, uploads it, attaches it to this invoice. Only the invoice detail screen shows it. */
export function AddProofAction({
  businessId,
  invoice,
  onAttached,
}: {
  businessId: number;
  invoice: Invoice;
  onAttached: (invoice: Invoice) => void;
}) {
  const { authedFetch } = useAuth();
  const busyRef = useRef(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  async function add() {
    if (busyRef.current) return;
    const files = await pickFiles({ accept: 'image/jpeg,image/png,image/webp' });
    const file = files[0];
    if (!file) return;
    setError(null);
    if (validateImageType(file)) {
      setError(s.wrongType);
      return;
    }
    busyRef.current = true;
    setBusy(true);
    try {
      const resized = await resizeImageForUpload(file);
      const form = new FormData();
      form.append('image', resized, resized.name);
      const uploaded = await authedFetch<{ proof_id: number }>(
        `/businesses/${businessId}/payment-proofs/`,
        { method: 'POST', body: form },
      );
      const updated = await authedFetch<Invoice>(
        `/businesses/${businessId}/invoices/${invoice.id}/payment-proof/`,
        { method: 'POST', body: { proof_id: uploaded.proof_id } },
      );
      onAttached(updated);
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 400 && err.message
          ? err.message
          : (refusalMessage(err, s.addProofPrefix) ?? s.addProofFailed),
      );
    } finally {
      busyRef.current = false;
      setBusy(false);
    }
  }

  return (
    <View>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={s.addProof}
        disabled={busy}
        onPress={add}
        style={styles.link}
      >
        <Small style={styles.linkText}>{busy ? s.uploading : s.addProof}</Small>
      </Pressable>
      {error ? <Small style={styles.error}>{error}</Small> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  link: { minHeight: 44, justifyContent: 'center' },
  linkText: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  error: { color: colours.danger },
});
