import React, { useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import type { Invoice } from '../api/invoices';
import { useAuth } from '../auth/AuthContext';
import { strings } from '../strings';
import { colours, fonts, radii, spacing, type } from '../theme/tokens';
import { Banner, Body, Small } from '../ui';
import { billDate } from './billText';
import { formatPaise, parseScaled } from './money';
import { modeLabel } from './PaymentPicker';
import { paise as typedPaise } from './splitPayment';
import { ProofViewer } from './ProofViewer';
import { PhotoModal, usePhotoUrl } from './usePhotoUrl';
import { formatPhone } from './validate';

const s = strings.invoice;
const m = strings.invoice.manage;
const pay = strings.invoice.payment;
const ib = strings.importInvoice.review;
const det = strings.importInvoice.detail;

const paise = (value: string): number => parseScaled(value, 2) ?? 0;

/** The whole invoice, in full: number, date, customer name and phone (when given), every item as
 * name / qty x rate / amount, and the totals as this invoice itself stored them: the Subtotal and Tax
 * rows show only when this invoice's own tax amount is above zero, with its own stored rate, never
 * today's setting. Used by the invoice detail, "Invoice created" and "already created" screens so
 * the three can't drift apart. */
const gi = strings.gstInvoice;

/** The one status chip of an invoice (Step L1: shown once, in the page header): Voided, Paid,
 * Part paid · ₹X due, or Unpaid. */
export function InvoiceStatusChip({ invoice }: { invoice: Invoice }) {
  if (invoice.status === 'void') {
    return (
      <View style={[styles.pill, styles.pillUnpaid]}>
        <Small style={styles.pillUnpaidText}>{m.statusVoided}</Small>
      </View>
    );
  }
  const paid = invoice.payment_status === 'paid';
  const partPaid = invoice.payment_status === 'part_paid';
  const duePaise = typedPaise(invoice.balance_due ?? '0');
  return (
    <View style={[styles.pill, paid ? styles.pillPaid : styles.pillUnpaid]}>
      <Small style={paid ? styles.pillPaidText : styles.pillUnpaidText}>
        {paid
          ? pay.paid
          : partPaid
            ? pay.split.partPaidChip(formatPaise(duePaise))
            : invoice.payment_status === 'on_tab'
              ? strings.tabs.onTab
              : pay.pillUnpaid}
      </Small>
    </View>
  );
}

/** The whole invoice stacked: info, payments, items. The detail screen lays the three out itself. */
export function InvoiceBody({ invoice }: { invoice: Invoice }) {
  return (
    <View style={styles.stack}>
      <InvoiceInfo invoice={invoice} showStatus />
      <InvoicePayments invoice={invoice} />
      <InvoiceItems invoice={invoice} />
    </View>
  );
}

/** Number, date, customer and phone (when given). `showStatus` adds the status chip row for screens
 * that do not show the chip in their own header. */
export function InvoiceInfo({
  invoice,
  showStatus = false,
}: {
  invoice: Invoice;
  showStatus?: boolean;
}) {
  const imported = invoice.source === 'imported';
  const gstDoc =
    invoice.document_type === 'tax_invoice' || invoice.document_type === 'bill_of_supply';
  const voided = invoice.status === 'void';
  return (
    <View style={styles.stack}>
      {gstDoc ? (
        <View style={styles.payRow}>
          <View style={[styles.pill, styles.pillPaid]}>
            <Small style={styles.pillPaidText}>
              {invoice.document_type === 'bill_of_supply' ? gi.billOfSupply : gi.taxInvoice}
            </Small>
          </View>
          {voided ? (
            <View style={[styles.pill, styles.pillUnpaid]}>
              <Small style={styles.pillUnpaidText}>{gi.cancelled}</Small>
            </View>
          ) : null}
        </View>
      ) : null}
      {imported ? (
        <View style={styles.payRow}>
          <View style={[styles.pill, styles.pillPaid]}>
            <Small style={styles.pillPaidText}>{strings.importInvoice.success.fromBill}</Small>
          </View>
          {invoice.partly_recorded ? (
            <View style={[styles.pill, styles.pillUnpaid]}>
              <Small style={styles.pillUnpaidText}>{strings.importInvoice.success.partly}</Small>
            </View>
          ) : null}
        </View>
      ) : null}
      {invoice.proof_already_used ? <Banner kind="warning">{pay.duplicate}</Banner> : null}
      <View style={styles.card}>
        {gstDoc && invoice.gst_number ? (
          <>
            <InfoRow label={m.body.number} value={invoice.gst_number} />
            <Small style={styles.muted}>{gi.reference(invoice.number)}</Small>
            <InfoRow
              label={gi.sellerRow}
              value={`${invoice.seller_name ?? ''}${invoice.seller_gstin ? ` · ${gi.gstin(invoice.seller_gstin)}` : ''}`}
            />
          </>
        ) : (
          <InfoRow label={m.body.number} value={invoice.number} />
        )}
        <InfoRow label={m.body.date} value={billDate(invoice.sale_date)} />
        {imported && invoice.bill_number_printed ? (
          <InfoRow label={det.billNumber} value={invoice.bill_number_printed} />
        ) : null}
        {imported && invoice.bill_date_printed ? (
          <InfoRow label={det.billDate} value={invoice.bill_date_printed} />
        ) : null}
        {invoice.customer_name ? (
          <InfoRow label={m.body.customer} value={invoice.customer_name} />
        ) : null}
        {invoice.customer_phone ? (
          <InfoRow label={m.body.phone} value={formatPhone(invoice.customer_phone)} />
        ) : null}
        {showStatus ? (
          <View style={styles.infoRow}>
            <Small style={styles.muted}>{pay.title}</Small>
            <InvoiceStatusChip invoice={invoice} />
          </View>
        ) : null}
      </View>
    </View>
  );
}

/** What was paid: each payment line, Paid / Balance due only when part paid, the tip on one line, and
 * the payment proof link. Nothing at all for an unpaid invoice. */
export function InvoicePayments({ invoice }: { invoice: Invoice }) {
  const [proofOpen, setProofOpen] = useState(false);
  const paid = invoice.payment_status === 'paid';
  const partPaid = invoice.payment_status === 'part_paid';
  const duePaise = typedPaise(invoice.balance_due ?? '0');
  const hasLines = (invoice.payments?.length ?? 0) > 0;
  if (!(paid || partPaid) || !(hasLines || invoice.proof_available || invoice.proof_removed)) {
    return null;
  }
  return (
    <View style={styles.stack}>
      <View style={styles.card}>
        {hasLines ? (
          <View style={styles.info}>
            <Small style={styles.muted}>{pay.split.detail.heading}</Small>
            {(invoice.payments ?? []).map((line) => (
              <View key={line.id} style={styles.payLine}>
                <View style={styles.flex}>
                  <Body style={styles.title}>
                    {modeLabel(line.mode)}
                    {line.payer_name ? ` · ${line.payer_name}` : ''}
                  </Body>
                  {line.cash_received !== null ? (
                    <Small style={styles.muted}>
                      {(line.mode === 'cash'
                        ? pay.split.detail.received
                        : pay.split.detail.receivedDigital)(
                        formatPaise(typedPaise(line.cash_received)),
                        formatPaise(typedPaise(line.change_given)),
                      )}
                    </Small>
                  ) : null}
                </View>
                <Body style={styles.title}>{formatPaise(typedPaise(line.amount))}</Body>
              </View>
            ))}
            {partPaid ? (
              <>
                <View style={styles.payLine}>
                  <Small style={[styles.muted, styles.flex]}>{pay.split.paidSoFar}</Small>
                  <Body style={styles.title}>
                    {formatPaise(typedPaise(invoice.paid_total ?? '0'))}
                  </Body>
                </View>
                <View style={styles.payLine}>
                  <Small style={[styles.muted, styles.flex]}>{pay.split.balanceRow}</Small>
                  <Body style={styles.due}>{formatPaise(duePaise)}</Body>
                </View>
              </>
            ) : null}
            {typedPaise(invoice.tip_amount ?? '0') > 0 ? (
              <View style={styles.tipRow}>
                <Body style={styles.title}>
                  {pay.split.detail.tip(
                    formatPaise(typedPaise(invoice.tip_amount ?? '0')),
                    modeLabel(invoice.tip_mode ?? ''),
                  )}
                </Body>
                <Small style={styles.muted}>{pay.split.detail.tipNote}</Small>
              </View>
            ) : null}
          </View>
        ) : null}
        {invoice.proof_available ? (
          <Pressable
            accessibilityRole="button"
            onPress={() => setProofOpen(true)}
            style={styles.link}
          >
            <Small style={styles.linkText}>{pay.viewProof}</Small>
          </Pressable>
        ) : null}
        {invoice.proof_removed ? <Small style={styles.muted}>{pay.proofRemoved}</Small> : null}
      </View>
      <ProofViewer invoiceId={invoice.id} visible={proofOpen} onClose={() => setProofOpen(false)} />
    </View>
  );
}

/** The items, their totals and (for an imported bill) the lines not recorded and the bill photo. */
export function InvoiceItems({ invoice }: { invoice: Invoice }) {
  const taxCharged = paise(invoice.tax_amount) > 0;
  const imported = invoice.source === 'imported';
  const notRecorded = imported ? invoice.lines.filter((line) => line.kind !== 'item') : [];
  const shownLines = imported
    ? invoice.lines.filter((line) => line.kind === 'item')
    : invoice.lines;
  const [billPhotoOpen, setBillPhotoOpen] = useState(false);
  const { businesses } = useAuth();
  const businessId = businesses[0]?.id;
  const billPhoto = usePhotoUrl(
    invoice.source === 'imported' && invoice.bill_photo_available && businessId
      ? `/businesses/${businessId}/invoices/${invoice.id}/bill-photo/`
      : null,
  );
  const gstDoc =
    invoice.document_type === 'tax_invoice' || invoice.document_type === 'bill_of_supply';
  const sacCodes = [...new Set(invoice.lines.map((l) => l.sac_code).filter(Boolean))];
  return (
    <View style={styles.stack}>
      <View style={styles.card}>
        <Body style={styles.title}>{m.items}</Body>
        {shownLines.map((line) => (
          <View key={line.id} style={styles.line}>
            <View style={styles.flex}>
              <Body style={styles.title}>{line.name}</Body>
              <Small style={styles.muted}>
                {Number(line.quantity)} × {formatPaise(paise(line.rate ?? '0'))}
              </Small>
            </View>
            <Body style={styles.title}>
              {formatPaise(paise((imported ? line.recorded_amount : line.amount) ?? '0'))}
            </Body>
          </View>
        ))}
        <View style={styles.totals}>
          {imported ? (
            <>
              {invoice.printed_items_total !== null ? (
                <View style={styles.row}>
                  <Body style={styles.muted}>{ib.itemsTotal}</Body>
                  <Body>{formatPaise(paise(invoice.printed_items_total))}</Body>
                </View>
              ) : null}
              {paise(invoice.discount_total) > 0 ? (
                <View style={styles.row}>
                  <Body style={styles.muted}>{ib.discount}</Body>
                  <Body>−{formatPaise(paise(invoice.discount_total))}</Body>
                </View>
              ) : null}
              {invoice.tax_lines.map((tax, index) => (
                <View key={`${tax.label}${index}`} style={styles.row}>
                  <Body style={styles.muted}>{tax.label}</Body>
                  <Body>{formatPaise(paise(tax.amount ?? '0'))}</Body>
                </View>
              ))}
              {invoice.round_off !== null ? (
                <View style={styles.row}>
                  <Body style={styles.muted}>{ib.roundOff}</Body>
                  <Body>
                    {invoice.round_off.startsWith('-') ? '−' : '+'}
                    {formatPaise(paise(invoice.round_off.replace('-', '')))}
                  </Body>
                </View>
              ) : null}
            </>
          ) : gstDoc ? (
            <>
              {(invoice.tax_summary ?? []).map((group) => {
                const half = String(Number(group.rate) / 2);
                return (
                  <React.Fragment key={group.rate}>
                    <View style={styles.row}>
                      <Body style={styles.muted}>{gi.taxableValue}</Body>
                      <Body>{formatPaise(paise(group.taxable))}</Body>
                    </View>
                    <View style={styles.row}>
                      <Body style={styles.muted}>{gi.cgst(half)}</Body>
                      <Body>{formatPaise(paise(group.cgst))}</Body>
                    </View>
                    <View style={styles.row}>
                      <Body style={styles.muted}>{gi.sgst(half)}</Body>
                      <Body>{formatPaise(paise(group.sgst))}</Body>
                    </View>
                  </React.Fragment>
                );
              })}
            </>
          ) : taxCharged ? (
            <>
              <View style={styles.row}>
                <Body style={styles.muted}>{s.subtotal}</Body>
                <Body>{formatPaise(paise(invoice.subtotal))}</Body>
              </View>
              <View style={styles.row}>
                <Body style={styles.muted}>{s.taxRow(String(Number(invoice.tax_rate)))}</Body>
                <Body>{formatPaise(paise(invoice.tax_amount))}</Body>
              </View>
            </>
          ) : null}
          <View style={styles.row}>
            <Body style={styles.title}>{gstDoc ? gi.invoiceTotal : s.total}</Body>
            <Body style={styles.totalValue}>{formatPaise(paise(invoice.total))}</Body>
          </View>
          {gstDoc && sacCodes.length === 1 ? (
            <Small style={styles.muted}>{gi.sac(sacCodes[0] as string)}</Small>
          ) : null}
          {invoice.document_type === 'bill_of_supply' ? (
            <Small style={styles.muted}>{invoice.legal_note || gi.compositionNote}</Small>
          ) : null}
        </View>
      </View>

      {imported && notRecorded.length > 0 ? (
        <View style={styles.card}>
          <Body style={styles.title}>{det.notRecorded}</Body>
          {notRecorded.map((line) => (
            <View key={line.id} style={styles.line}>
              <View style={styles.flex}>
                <Body style={styles.title}>{line.name_as_printed || line.name}</Body>
                <Small style={styles.muted}>
                  {line.kind === 'skipped' ? det.skippedTag : det.notItemTag}
                </Small>
              </View>
              <Body style={styles.muted}>
                {line.amount ? formatPaise(paise(line.amount)) : '—'}
              </Body>
            </View>
          ))}
        </View>
      ) : null}

      {imported && (invoice.bill_photo_available || invoice.bill_photo_removed) ? (
        <View style={styles.card}>
          <Body style={styles.title}>{det.photoTitle}</Body>
          {invoice.bill_photo_removed ? (
            <>
              <Body style={styles.muted}>{det.photoRemoved}</Body>
              <Small style={styles.muted}>{det.photoGone}</Small>
            </>
          ) : (
            <Pressable
              accessibilityRole="button"
              onPress={() => billPhoto.url && setBillPhotoOpen(true)}
              style={styles.photoRow}
            >
              {billPhoto.url
                ? React.createElement('img', {
                    src: billPhoto.url,
                    alt: det.photoTitle,
                    style: {
                      width: 64,
                      height: 64,
                      objectFit: 'cover',
                      borderRadius: radii.md,
                      border: `2px solid ${colours.mint}`,
                    },
                  })
                : null}
              <Small style={styles.linkText}>{det.photoTap}</Small>
            </Pressable>
          )}
          <PhotoModal
            url={billPhoto.url}
            visible={billPhotoOpen}
            onClose={() => setBillPhotoOpen(false)}
          />
        </View>
      ) : null}
    </View>
  );
}

function InfoRow({ label, value }: { label: string; value: string }) {
  return (
    <View style={styles.infoRow}>
      <Small style={styles.muted}>{label}</Small>
      <Body style={[styles.title, styles.infoValue]}>{value}</Body>
    </View>
  );
}

const styles = StyleSheet.create({
  stack: { gap: spacing.md },
  card: {
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.lg,
    padding: spacing.md,
    gap: spacing.sm,
    backgroundColor: colours.card,
  },
  info: { gap: 2 },
  // Label and value on one line where it fits; the value wraps under it only when it must.
  infoRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'baseline',
    justifyContent: 'space-between',
    columnGap: spacing.sm,
  },
  infoValue: { flexShrink: 1, textAlign: 'right' },
  tipRow: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'baseline', columnGap: spacing.sm },
  flex: { flex: 1, minWidth: 0 },
  title: { fontFamily: fonts.bodyExtraBold },
  due: { fontFamily: fonts.bodyExtraBold, color: colours.warning },
  muted: { color: colours.muted },
  line: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    paddingVertical: spacing.xs,
  },
  totals: { gap: spacing.xs },
  row: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: spacing.sm,
  },
  photoRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.md, minHeight: 64 },
  payRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.md, flexWrap: 'wrap' },
  payLine: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    paddingVertical: spacing.xs,
  },
  pill: {
    minHeight: 28,
    justifyContent: 'center',
    paddingHorizontal: spacing.sm,
    borderRadius: radii.pill,
  },
  pillPaid: { backgroundColor: colours.mint },
  pillPaidText: { color: colours.success, fontFamily: fonts.bodyExtraBold },
  pillUnpaid: { backgroundColor: colours.background, borderWidth: 1, borderColor: colours.warning },
  pillUnpaidText: { color: colours.warning, fontFamily: fonts.bodyExtraBold },
  link: { minHeight: 44, justifyContent: 'center' },
  linkText: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  totalValue: { fontFamily: fonts.headingBold, fontSize: type.lg },
});
