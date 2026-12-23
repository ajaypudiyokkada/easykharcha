import React, { useState } from 'react';
import { Linking, StyleSheet, View } from 'react-native';

import type { Invoice, InvoiceSettings } from '../api/invoices';
import { useAuth } from '../auth/AuthContext';
import { strings } from '../strings';
import { colours, spacing } from '../theme/tokens';
import { Banner, Body, Button, MobileField, Sheet } from '../ui';
import {
  buildBillDocument,
  buildBillText,
  buildReceiptLines,
  orderBillLine,
  type BillBusiness,
} from './billText';
import { printBillDocument, printReceipt, ROLL_COLUMNS, type BillSize } from './print';
import { normaliseIndianMobile } from './validate';
import { WaStatusLine } from './WaStatusLine';

const s = strings.invoice.manage;

/** "Send on WhatsApp" and "Print invoice" for one invoice: shared by the success, already-created
 * and detail screens so they behave identically. Bill header details (address, phone, GSTIN) are
 * read from the invoice settings at the moment of sending/printing. */
export function InvoiceActions({ invoice }: { invoice: Invoice }) {
  const share = useInvoiceShare(invoice);
  return (
    <View style={styles.stack}>
      {share.error ? <Banner kind="error">{share.error}</Banner> : null}
      <WaStatusLine invoice={invoice} />
      <Button
        label={s.sendWhatsApp}
        variant="primary"
        onPress={share.onSend}
        disabled={share.busy}
      />
      <Button label={s.print} variant="secondary" onPress={share.onPrint} disabled={share.busy} />
      {share.phoneSheet}
    </View>
  );
}

/** The send and print logic of `InvoiceActions`, for a screen that lays its own buttons out (the
 * invoice detail: a side panel on desktop, a sticky bar on a phone). Render `phoneSheet` once. */
export function useInvoiceShare(invoice: Invoice | null) {
  const { authedFetch, businesses } = useAuth();
  const business = businesses[0];
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [phoneVisible, setPhoneVisible] = useState(false);
  const [phone, setPhone] = useState('');
  const [phoneError, setPhoneError] = useState<string | undefined>();

  /** The invoice with its "Order: Table 4 · Token T-042" line added, when it came from an order and
   * the business shows the token on the bill. Everything else is the invoice as it was. */
  function withOrderLine(row: Invoice, showToken: boolean): Invoice & { order_line?: string } {
    const tokens = row.tokens ?? [];
    if (!showToken || !row.order_id || tokens.length === 0) return row;
    return {
      ...row,
      order_line: orderBillLine(
        row.order_label,
        tokens.map((t) => t.display),
      ),
    };
  }

  async function billBusiness(): Promise<
    (BillBusiness & { showToken: boolean; size: BillSize }) | null
  > {
    if (!business) return null;
    try {
      const row = await authedFetch<InvoiceSettings>(
        `/businesses/${business.id}/invoice-settings/`,
      );
      return {
        name: business.name,
        address: row.bill_address,
        phone: row.bill_phone,
        gstin: row.bill_gstin,
        showToken: row.show_token_on_bill === true,
        size: row.bill_print_size ?? '80',
      };
    } catch {
      setError(s.actionFailed);
      return null;
    }
  }

  async function sendTo(normalisedPhone: string) {
    if (!invoice) return;
    setBusy(true);
    setError(null);
    const details = await billBusiness();
    setBusy(false);
    if (!details) return;
    const text = buildBillText(details, withOrderLine(invoice, details.showToken));
    // wa.me wants the number as country code + digits, no plus sign.
    const url = `https://wa.me/${normalisedPhone.replace('+', '')}?text=${encodeURIComponent(text)}`;
    Linking.openURL(url).catch(() => setError(s.actionFailed));
  }

  function onSend() {
    if (!invoice) return;
    if (invoice.customer_phone) {
      void sendTo(invoice.customer_phone);
    } else {
      setPhone('');
      setPhoneError(undefined);
      setPhoneVisible(true);
    }
  }

  function onSendFromSheet() {
    const normalised = normaliseIndianMobile(phone);
    // Empty is not allowed here (unlike the optional field on the form): a number is the whole point.
    if (!normalised) {
      setPhoneError(s.phoneSheet.invalid);
      return;
    }
    // Used for this send only: there is no edit endpoint for an invoice's phone, so nothing is saved.
    setPhoneVisible(false);
    void sendTo(normalised);
  }

  async function onPrint() {
    if (!invoice) return;
    setBusy(true);
    setError(null);
    const details = await billBusiness();
    setBusy(false);
    if (!details) return;
    const bill = withOrderLine(invoice, details.showToken);
    const printed =
      details.size === 'a4' || details.size === 'a5'
        ? printBillDocument(buildBillDocument(details, bill), details.size)
        : printReceipt(buildReceiptLines(details, bill, ROLL_COLUMNS[details.size]), details.size);
    if (!printed) setError(s.printUnavailable);
  }

  const phoneSheet = (
    <Sheet visible={phoneVisible} onClose={() => setPhoneVisible(false)} title={s.phoneSheet.title}>
      <View style={styles.stack}>
        <Body style={styles.muted}>{s.phoneSheet.lead}</Body>
        <MobileField
          label={s.phoneSheet.label}
          value={phone}
          onChangeText={(text) => {
            setPhone(text);
            setPhoneError(undefined);
          }}
          prefix={false}
          optional={false}
          error={phoneError}
          autoFocus
        />
        <Button label={s.phoneSheet.send} variant="primary" onPress={onSendFromSheet} />
        <Button
          label={s.phoneSheet.cancel}
          variant="secondary"
          onPress={() => setPhoneVisible(false)}
        />
      </View>
    </Sheet>
  );

  return { onSend, onPrint, busy, error, phoneSheet };
}

const styles = StyleSheet.create({
  stack: { gap: spacing.sm },
  muted: { color: colours.muted },
});
