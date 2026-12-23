import { useLocalSearchParams } from 'expo-router';
import React, { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, ScrollView, StyleSheet, View } from 'react-native';

import { api, ApiError } from '../../src/api/client';
import {
  buildBillDocument,
  type BillBusiness,
  type BillInvoice,
} from '../../src/invoices/billText';
import { strings } from '../../src/strings';
import { colours, fonts, radii, spacing } from '../../src/theme/tokens';
import { Body, Button, Heading, Small } from '../../src/ui';

const s = strings.waBill;

type PublicBill = { business: BillBusiness; invoice: BillInvoice; voided: boolean };

/** The customer's bill, opened from the WhatsApp link. No sign-in, read-only, never indexed. It shows
 * the same words and numbers as the WhatsApp text and the printed bill (buildBillDocument). */
export default function PublicBillPage() {
  const { token } = useLocalSearchParams<{ token: string }>();
  const [bill, setBill] = useState<PublicBill | null>(null);
  const [failure, setFailure] = useState<'invalid' | 'network' | null>(null);

  // Search engines must not list a customer's bill (the server also sends X-Robots-Tag).
  useEffect(() => {
    if (typeof document === 'undefined') return;
    document.title = `${s.pageTitle} · EasyKharcha`;
    const meta = document.createElement('meta');
    meta.name = 'robots';
    meta.content = 'noindex, nofollow';
    document.head.appendChild(meta);
    return () => {
      document.head.removeChild(meta);
    };
  }, []);

  const load = useCallback(() => {
    if (!token) return;
    setFailure(null);
    api<PublicBill>(`/public/bills/${encodeURIComponent(token)}/`)
      .then(setBill)
      .catch((error: unknown) =>
        setFailure(error instanceof ApiError && error.status === 404 ? 'invalid' : 'network'),
      );
  }, [token]);
  useEffect(load, [load]);

  if (failure) {
    return (
      <View style={styles.center}>
        <Heading level={2}>{failure === 'invalid' ? s.loadFailed : s.loadError}</Heading>
        {failure === 'network' ? <Button label={s.retry} variant="primary" onPress={load} /> : null}
      </View>
    );
  }
  if (!bill) {
    return (
      <View style={styles.center}>
        <ActivityIndicator color={colours.primary} />
      </View>
    );
  }

  const doc = buildBillDocument(bill.business, bill.invoice);
  return (
    <ScrollView style={styles.page} contentContainerStyle={styles.content}>
      <View style={styles.card}>
        {bill.voided ? (
          <View style={styles.stamp} accessibilityRole="alert">
            <Body style={styles.stampText}>{s.cancelled.toUpperCase()}</Body>
          </View>
        ) : null}
        <View style={styles.centered}>
          {doc.header.map((line, index) => (
            <Body key={line + index} style={index === 0 ? styles.name : styles.headerLine}>
              {line}
            </Body>
          ))}
          {doc.title ? <Body style={styles.title}>{doc.title}</Body> : null}
        </View>
        <View style={styles.block}>
          {doc.meta.map((line) => (
            <Small key={line} style={styles.muted}>
              {line}
            </Small>
          ))}
        </View>
        <View style={[styles.block, styles.rule]}>
          {doc.rows.map((row, index) => (
            <View key={row.name + index} style={styles.row}>
              <View style={styles.rowText}>
                <Body style={styles.bold}>{row.name}</Body>
                <Small style={styles.muted}>
                  {row.quantity} × {row.rate}
                </Small>
              </View>
              <Body style={styles.bold}>{row.amount}</Body>
            </View>
          ))}
        </View>
        <View style={[styles.block, styles.rule]}>
          {doc.totals.map((total) => (
            <View key={total.label} style={styles.row}>
              <Body style={total.strong ? styles.totalLabel : styles.muted}>{total.label}</Body>
              <Body style={total.strong ? styles.totalValue : styles.bold}>{total.value}</Body>
            </View>
          ))}
        </View>
        {doc.notes.length > 0 ? (
          <View style={styles.block}>
            {doc.notes.map((note) => (
              <Small key={note} style={styles.muted}>
                {note}
              </Small>
            ))}
          </View>
        ) : null}
        <View style={[styles.block, styles.rule]}>
          {doc.payment.map((line) => (
            <Body key={line} style={styles.bold}>
              {line}
            </Body>
          ))}
          {bill.voided ? <Body style={styles.void}>{s.cancelledNote}</Body> : null}
        </View>
        <Small style={[styles.muted, styles.centered]}>Thank you.</Small>
      </View>
    </ScrollView>
  );
}

const styles = StyleSheet.create({
  page: { flex: 1, backgroundColor: colours.background },
  content: { alignItems: 'center', padding: spacing.lg, paddingBottom: spacing.xxxl },
  center: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.lg,
    padding: spacing.xl,
    backgroundColor: colours.background,
  },
  card: {
    width: '100%',
    maxWidth: 480,
    backgroundColor: colours.card,
    borderRadius: radii.lg,
    padding: spacing.xl,
    gap: spacing.md,
  },
  centered: { alignItems: 'center', gap: spacing.xs },
  block: { gap: spacing.xs },
  rule: { borderTopWidth: 1, borderTopColor: colours.mint, paddingTop: spacing.md },
  row: { flexDirection: 'row', justifyContent: 'space-between', gap: spacing.md },
  rowText: { flex: 1, minWidth: 0 },
  name: { fontFamily: fonts.heading, fontSize: 20, color: colours.text, textAlign: 'center' },
  headerLine: { color: colours.muted, textAlign: 'center' },
  title: { fontFamily: fonts.bodyBold, color: colours.text, marginTop: spacing.xs },
  muted: { color: colours.muted },
  bold: { fontFamily: fonts.bodyBold, color: colours.text },
  totalLabel: { fontFamily: fonts.bodyBold, color: colours.text, fontSize: 18 },
  totalValue: { fontFamily: fonts.bodyBold, color: colours.primary, fontSize: 18 },
  stamp: {
    alignSelf: 'center',
    borderWidth: 3,
    borderColor: colours.danger,
    borderRadius: radii.sm,
    paddingHorizontal: spacing.lg,
    paddingVertical: spacing.xs,
    transform: [{ rotate: '-6deg' }],
  },
  stampText: { color: colours.danger, fontFamily: fonts.bodyBold, letterSpacing: 2 },
  void: { color: colours.danger },
});
