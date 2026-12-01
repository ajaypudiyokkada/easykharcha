import { Redirect, useLocalSearchParams, useRouter } from 'expo-router';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, TextInput, View } from 'react-native';

import { ApiError } from '../../src/api/client';
import type { Invoice, InvoiceSettings } from '../../src/api/invoices';
import type { SellItem } from '../../src/api/stock';
import { useAuth } from '../../src/auth/AuthContext';
import { can } from '../../src/auth/permissions';
import { formatDate } from '../../src/format';
import { gstSplit } from '../../src/invoices/gstMath';
import { AddItemSheet } from '../../src/invoices/AddItemSheet';
import { DateField } from '../../src/invoices/DateField';
import { InvoiceActions } from '../../src/invoices/InvoiceActions';
import { InvoiceBody } from '../../src/invoices/InvoiceBody';
import { modeLabel, PaymentPicker } from '../../src/invoices/PaymentPicker';
import { bodySignature, refusalMessage } from '../../src/invoices/refusal';
import {
  emptyDraft,
  invoiceDraftStorage,
  newIdempotencyKey,
  type InvoiceDraft,
  type InvoiceLineDraft,
} from '../../src/invoices/draft';
import {
  formatPaise,
  invoiceTotals,
  lineAmountPaise,
  paiseToDecimal,
  parseScaled,
} from '../../src/invoices/money';
import {
  businessToday,
  formatPhone,
  isOldDate,
  isValidIsoDate,
  normaliseIndianMobile,
  quantityMilli,
  ratePaise,
} from '../../src/invoices/validate';
import { strings } from '../../src/strings';
import { colours, fonts, radii, spacing, type } from '../../src/theme/tokens';
import {
  Banner,
  Body,
  Button,
  ConfirmDialog,
  Heading,
  Icon,
  NoAccess,
  Screen,
  Small,
  TextField,
  MobileField,
} from '../../src/ui';
import { MIN_TOUCH_TARGET } from '../../src/ui/constants';

const s = strings.invoice;
const g = strings.gstInvoice;

type Stage =
  | { kind: 'form' }
  | { kind: 'review' }
  | { kind: 'success'; invoice: Invoice }
  | { kind: 'already'; invoice: Invoice };

type FormErrors = {
  date?: string;
  phone?: string;
  lines?: string;
  mode?: string;
  proof?: string;
  rows: Record<number, { quantity?: string; rate?: string }>;
};

const NO_ERRORS: FormErrors = { rows: {} };

/** "220.00" (an API price) -> "220"; "220.50" stays. */
function plainRate(price: string): string {
  return price.replace(/\.00$/, '');
}

function lineAmount(line: InvoiceLineDraft): number | null {
  const qty = quantityMilli(line);
  const rate = ratePaise(line);
  return qty !== null && rate !== null ? lineAmountPaise(qty, rate) : null;
}

export default function CreateInvoice() {
  const router = useRouter();
  const { status, user, businesses, authedFetch } = useAuth();
  const params = useLocalSearchParams<{ returnTo?: string; date?: string }>();
  const business = businesses[0];
  const permissions = business?.permissions ?? [];
  const timezone = business?.timezone ?? 'Asia/Kolkata';
  const isOwner = can(permissions, 'settings.manage');
  const backPath = params.returnTo === 'sales' ? '/sales' : '/home';
  const hubPath = `/record-sale?returnTo=${params.returnTo === 'sales' ? 'sales' : 'home'}`;
  const today = businessToday(timezone);

  const [draft, setDraft] = useState<InvoiceDraft | null>(null);
  const [stage, setStage] = useState<Stage>({ kind: 'form' });
  const [errors, setErrors] = useState<FormErrors>(NO_ERRORS);
  const [sellItems, setSellItems] = useState<SellItem[] | null>(null);
  const [itemsFailed, setItemsFailed] = useState(false);
  const [settings, setSettings] = useState<InvoiceSettings | null>(null);
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(false);
  const [gstError, setGstError] = useState<'setup' | 'rate' | null>(null);
  const [addVisible, setAddVisible] = useState(false);
  const [cancelVisible, setCancelVisible] = useState(false);
  // The line just removed from the list, kept for a few seconds so "Undo" can put it back.
  const [removed, setRemoved] = useState<{ line: InvoiceLineDraft; index: number } | null>(null);
  const savingRef = useRef(false);
  const [refusal, setRefusal] = useState<string | null>(null);
  const refusedSig = useRef<string | null>(null);

  useEffect(() => {
    if (!removed) return;
    const timer = setTimeout(() => setRemoved(null), 5000);
    return () => clearTimeout(timer);
  }, [removed]);

  // Restore a saved draft, or start a fresh one (and so a fresh idempotency key).
  useEffect(() => {
    if (!business) return;
    let cancelled = false;
    invoiceDraftStorage.load(business.id).then((saved) => {
      if (cancelled) return;
      setDraft(saved ?? emptyDraft(today));
      if (saved?.step === 'review') setStage({ kind: 'review' });
    });
    return () => {
      cancelled = true;
    };
    // today only matters for a brand-new draft.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [business?.id]);

  // Keep the draft on the device while the owner is still working on it.
  useEffect(() => {
    if (!business || !draft) return;
    if (stage.kind === 'success' || stage.kind === 'already') return;
    invoiceDraftStorage.save(business.id, {
      ...draft,
      step: stage.kind === 'review' ? 'review' : 'form',
    });
  }, [business, draft, stage.kind]);

  const loadItems = useCallback(() => {
    if (!business) return;
    setItemsFailed(false);
    authedFetch<SellItem[]>(`/businesses/${business.id}/sell-items/`)
      .then(setSellItems)
      .catch(() => setItemsFailed(true));
  }, [authedFetch, business]);

  useEffect(() => {
    loadItems();
  }, [loadItems]);

  useEffect(() => {
    if (!business) return;
    authedFetch<InvoiceSettings>(`/businesses/${business.id}/invoice-settings/`)
      .then(setSettings)
      .catch(() => setSettings(null));
  }, [authedFetch, business]);

  // Step 91: the kind of document a new bill will be. GST modes ignore the flat tax; the server is
  // the judge of the final numbers.
  const requireProof = settings?.require_payment_proof === true;
  const gstMode = settings?.gst_mode ?? 'off';
  const gstRate = settings?.gst_food_rate ?? null;
  const taxEnabled = gstMode === 'off' && (settings?.invoice_tax_enabled ?? false);
  const taxRateText = settings?.invoice_tax_rate ?? '0';
  const taxRateHundredths = parseScaled(taxRateText, 2) ?? 0;
  const taxRateLabel = String(Number(taxRateText));

  const lines = draft?.lines ?? [];
  const amounts = lines.map((line) => lineAmount(line) ?? 0);
  const gst = useMemo(
    () =>
      gstMode === 'tax_invoice' && gstRate
        ? gstSplit(
            amounts.reduce((sum, amount) => sum + amount, 0),
            gstRate,
          )
        : null,
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [JSON.stringify(amounts), gstMode, gstRate],
  );
  const totals = useMemo(() => {
    if (gst) return { subtotal: gst.taxable, tax: gst.tax, total: gst.total };
    return invoiceTotals(amounts, taxEnabled, taxRateHundredths);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [JSON.stringify(amounts), taxEnabled, taxRateHundredths, gst]);
  const gstRateHalf = gstRate ? String(Number(gstRate) / 2) : '';
  const gstCompositionNote = gstMode === 'bill_of_supply' ? g.compositionNote : '';

  if (status === 'bootstrapping' || (status === 'signedIn' && business && !draft)) {
    return (
      <View style={styles.loading}>
        <ActivityIndicator color={colours.primary} />
      </View>
    );
  }
  if (status === 'signedOut' || !user) {
    return <Redirect href="/login" />;
  }
  if (!can(permissions, 'sales.create') || !business || !draft) {
    return (
      <Screen>
        <Header title={s.title} onBack={() => router.replace(hubPath)} />
        <NoAccess />
      </Screen>
    );
  }

  const businessId = business.id;
  const dateIsOld = isOldDate(draft.date, today);

  function update(patch: Partial<InvoiceDraft>) {
    setDraft((current) => (current ? { ...current, ...patch } : current));
    setFailed(false);
    setRefusal(null);
  }

  function updateLine(index: number, patch: Partial<InvoiceLineDraft>) {
    setDraft((current) =>
      current
        ? { ...current, lines: current.lines.map((l, i) => (i === index ? { ...l, ...patch } : l)) }
        : current,
    );
    setFailed(false);
  }

  function addItem(item: SellItem, quantity: number) {
    setDraft((current) => {
      if (!current) return current;
      const existing = current.lines.findIndex((l) => l.sellItemId === item.id);
      if (existing >= 0) {
        // An item already on the bill gets the chosen quantity added to its existing line.
        const qty = (parseScaled(current.lines[existing].quantity, 0) ?? 0) + quantity;
        return {
          ...current,
          lines: current.lines.map((l, i) =>
            i === existing ? { ...l, quantity: String(qty) } : l,
          ),
        };
      }
      return {
        ...current,
        lines: [
          ...current.lines,
          {
            sellItemId: item.id,
            name: item.name,
            quantity: String(quantity),
            rate: plainRate(item.selling_price),
          },
        ],
      };
    });
    setErrors(NO_ERRORS);
    setFailed(false);
  }

  function removeWithUndo(index: number) {
    const line = draft?.lines[index];
    if (!line) return;
    setRemoved({ line, index });
    removeLine(index);
  }

  function undoRemove() {
    if (!removed) return;
    const { line, index } = removed;
    setDraft((current) => {
      if (!current || current.lines.some((l) => l.sellItemId === line.sellItemId)) return current;
      const lines = [...current.lines];
      lines.splice(Math.min(index, lines.length), 0, line);
      return { ...current, lines };
    });
    setRemoved(null);
  }

  /** Modify from the Add item sheet: the line's quantity becomes exactly this. */
  function setItemQuantity(item: SellItem, quantity: number) {
    const index = lines.findIndex((l) => l.sellItemId === item.id);
    if (index >= 0) updateLine(index, { quantity: String(quantity) });
  }

  function removeItem(item: SellItem) {
    const index = lines.findIndex((l) => l.sellItemId === item.id);
    if (index >= 0) removeLine(index);
  }

  function removeLine(index: number) {
    setDraft((current) =>
      current ? { ...current, lines: current.lines.filter((_, i) => i !== index) } : current,
    );
    setErrors(NO_ERRORS);
  }

  function step(index: number, delta: number) {
    const current = parseScaled(lines[index].quantity, 0) ?? 0;
    updateLine(index, { quantity: String(Math.max(0, current + delta)) });
  }

  /** Mirrors the server's rules; returns the errors (empty when the form can go to review). */
  function validate(): FormErrors {
    const next: FormErrors = { rows: {} };
    if (!isValidIsoDate(draft!.date)) next.date = s.errors.dateInvalid;
    else if (draft!.date > today) next.date = s.errors.futureDate;
    if (normaliseIndianMobile(draft!.phone) === null) next.phone = s.errors.phone;
    if (draft!.lines.length === 0) next.lines = s.errors.noItems;
    if (draft!.paid && draft!.mode === '') next.mode = strings.invoice.payment.modeRequired;
    else if (requireProof && draft!.paid && draft!.mode !== 'cash' && draft!.proofId === null) {
      next.proof = strings.invoice.payment.proofRequired;
    }
    draft!.lines.forEach((line, index) => {
      const row: { quantity?: string; rate?: string } = {};
      if (quantityMilli(line) === null) row.quantity = s.errors.quantity;
      if (ratePaise(line) === null) row.rate = s.errors.rate;
      if (row.quantity || row.rate) next.rows[index] = row;
    });
    return next;
  }

  function hasErrors(e: FormErrors): boolean {
    return Boolean(
      e.date || e.phone || e.lines || e.mode || e.proof || Object.keys(e.rows).length > 0,
    );
  }

  function goToReview() {
    const found = validate();
    setErrors(found);
    if (hasErrors(found)) return;
    setStage({ kind: 'review' });
  }

  /** Server 400 -> the right field. Returns true when it was one we could place. */
  function applyServerErrors(err: ApiError): boolean {
    const next: FormErrors = { rows: {} };
    const fields = err.fieldErrors ?? {};
    if (fields.sale_date) next.date = s.errors.futureDate;
    if (fields.customer_phone) next.phone = s.errors.phone;
    if (fields.lines) next.lines = s.errors.noItems;
    if (fields.payment_mode) next.mode = strings.invoice.payment.modeRequired;
    if (fields.proof_id) {
      // The proof is missing, used, or expired: drop it and ask for the photo again.
      next.proof = strings.invoice.payment.proofInvalid;
      update({ proofId: null });
    }
    for (const row of err.rowErrors ?? []) {
      const index = row.row - 1;
      const current = next.rows[index] ?? {};
      if (row.field === 'quantity') current.quantity = s.errors.quantity;
      else current.rate = s.errors.rate;
      next.rows[index] = current;
    }
    if (!hasErrors(next)) return false;
    setErrors(next);
    setStage({ kind: 'form' });
    return true;
  }

  async function createInvoice() {
    if (savingRef.current || !draft) return;
    savingRef.current = true;
    setSaving(true);
    setFailed(false);
    setRefusal(null);
    setGstError(null);
    let httpStatus = 0;
    let sentSig: string | null = null;
    try {
      const phone = normaliseIndianMobile(draft.phone) ?? '';
      const payload = {
        sale_date: draft.date,
        customer_name: draft.name.trim(),
        ...(phone ? { customer_phone: phone } : {}),
        lines: draft.lines.map((line) => ({
          sell_item: line.sellItemId,
          quantity: String(parseScaled(line.quantity, 0)),
          rate: paiseToDecimal(ratePaise(line) ?? 0),
        })),
        // Sent only so the server can double-check them; it always computes its own.
        subtotal: paiseToDecimal(totals.subtotal),
        tax_amount: paiseToDecimal(totals.tax),
        total: paiseToDecimal(totals.total),
        ...(draft.paid && draft.mode
          ? {
              payment: {
                mode: draft.mode,
                ...(draft.mode !== 'cash' && draft.proofId !== null
                  ? { proof_id: draft.proofId }
                  : {}),
              },
            }
          : {}),
      };
      // A network retry reuses the key. After a refusal the same body may reuse it; a changed body
      // gets a new key (the old one belongs to the request that was refused).
      sentSig = bodySignature(payload);
      let key = draft.key;
      if (refusedSig.current !== null && refusedSig.current !== sentSig) {
        key = newIdempotencyKey();
        update({ key });
      }
      const invoice = await authedFetch<Invoice>(`/businesses/${businessId}/invoices/`, {
        method: 'POST',
        onResponse: (code) => {
          httpStatus = code;
        },
        body: { ...payload, idempotency_key: key },
      });
      refusedSig.current = null;
      await invoiceDraftStorage.clear(businessId);
      setStage(httpStatus === 200 ? { kind: 'already', invoice } : { kind: 'success', invoice });
    } catch (err) {
      if (err instanceof ApiError && err.code === 'GST_SETUP_INCOMPLETE') {
        setGstError('setup');
      } else if (err instanceof ApiError && err.code === 'GST_RATE_MISSING') {
        setGstError('rate');
      } else if (
        err instanceof ApiError &&
        err.status === 400 &&
        !err.fieldErrors?.proof_id &&
        applyServerErrors(err)
      ) {
        // Placed on the form; nothing else to show.
      } else {
        const message = refusalMessage(err, s.refusal.createPrefix);
        if (message) {
          // A proof the server can't use is dropped, so Back -> add it again works.
          if (err instanceof ApiError && err.fieldErrors?.proof_id && draft.proofId !== null) {
            update({ proofId: null });
          }
          refusedSig.current = sentSig;
          setRefusal(message);
        } else {
          setFailed(true);
        }
      }
    } finally {
      savingRef.current = false;
      setSaving(false);
    }
  }

  function finish() {
    router.replace(`${backPath}?saved=sales`);
  }

  async function cancelDraft() {
    await invoiceDraftStorage.clear(businessId);
    setCancelVisible(false);
    router.replace(hubPath);
  }

  if (stage.kind === 'success' || stage.kind === 'already') {
    return (
      <Screen>
        <ResultView invoice={stage.invoice} already={stage.kind === 'already'} onDone={finish} />
      </Screen>
    );
  }

  const customerLabel = draft.name.trim();
  const phoneNormalised = normaliseIndianMobile(draft.phone) ?? '';

  if (stage.kind === 'review') {
    return (
      <Screen>
        <View style={styles.page}>
          <Header title={s.reviewScreen.title} onBack={() => setStage({ kind: 'form' })} />
          <Small style={styles.subtitle}>{s.reviewScreen.subtitle}</Small>

          {refusal ? (
            <View style={styles.failBox}>
              <Banner kind="error">{refusal}</Banner>
              <Small>{s.refusal.fixAndRetry}</Small>
            </View>
          ) : null}
          {failed ? (
            <View style={styles.failBox}>
              <Banner kind="error">{s.failed}</Banner>
              <Button
                label={s.tryAgain}
                variant="secondary"
                onPress={createInvoice}
                disabled={saving}
              />
            </View>
          ) : null}
          {dateIsOld ? <OldDateBanner onChange={() => setStage({ kind: 'form' })} /> : null}

          <View style={styles.card}>
            <SummaryRow
              label={s.dateLabel}
              value={formatDate(`${draft.date}T00:00:00Z`, 'UTC')}
              action={{ label: s.reviewScreen.change, onPress: () => setStage({ kind: 'form' }) }}
            />
            {customerLabel ? (
              <SummaryRow label={s.reviewScreen.customer} value={customerLabel} />
            ) : null}
            {phoneNormalised ? (
              <SummaryRow label={s.reviewScreen.phone} value={formatPhone(phoneNormalised)} />
            ) : null}
            <SummaryRow
              label={strings.invoice.payment.reviewRow}
              value={
                draft.paid
                  ? strings.invoice.payment.reviewPaid(
                      modeLabel(draft.mode),
                      draft.mode !== 'cash' && draft.proofId !== null,
                    )
                  : strings.invoice.payment.reviewUnpaid
              }
              action={{
                label: strings.invoice.payment.change,
                onPress: () => setStage({ kind: 'form' }),
              }}
            />
            {gstMode !== 'off' ? (
              <SummaryRow
                label={s.reviewScreen.title}
                value={gstMode === 'bill_of_supply' ? g.billOfSupply : g.taxInvoice}
              />
            ) : null}
            <SummaryRow label={s.reviewScreen.number} value={s.reviewScreen.numberLater} muted />
          </View>

          <View style={styles.card}>
            <Body style={styles.sectionTitle}>{s.reviewScreen.items}</Body>
            {lines.map((line, index) => (
              <View key={line.sellItemId} style={styles.reviewLine}>
                <View style={styles.flex}>
                  <Body style={styles.lineName}>{line.name}</Body>
                  <Small style={styles.muted}>
                    {line.quantity} × {formatPaise(ratePaise(line) ?? 0)}
                  </Small>
                </View>
                <Body style={styles.lineName}>{formatPaise(amounts[index])}</Body>
              </View>
            ))}
            <TotalsBlock
              totals={totals}
              taxEnabled={taxEnabled}
              taxRateLabel={taxRateLabel}
              gst={gst ? { half: gst.half, rateHalf: gstRateHalf } : null}
              note={gstCompositionNote}
            />
          </View>

          {gstError ? (
            <View style={styles.failBox}>
              <Banner kind="error">
                {gstError === 'setup' ? g.setupIncomplete : g.rateMissing}
              </Banner>
              {gstError === 'setup' ? (
                <Button
                  label={g.goSettings}
                  variant="secondary"
                  onPress={() => router.push('/invoices/settings')}
                />
              ) : null}
            </View>
          ) : null}
          <Button
            label={saving ? s.reviewScreen.saving : s.reviewScreen.create}
            variant="primary"
            onPress={createInvoice}
            disabled={saving}
          />
          <Button
            label={s.reviewScreen.back}
            variant="secondary"
            onPress={() => setStage({ kind: 'form' })}
            disabled={saving}
          />
        </View>
      </Screen>
    );
  }

  // --- the form ---
  const visibleItems = sellItems ?? [];

  return (
    <Screen>
      <View style={styles.page}>
        <Header
          title={s.title}
          onBack={() => router.replace(hubPath)}
          right={
            <Pressable
              accessibilityRole="button"
              onPress={() => router.push('/invoices')}
              style={styles.linkBtn}
            >
              <Small style={styles.linkText}>{s.recentInvoices}</Small>
            </Pressable>
          }
        />
        <Small style={styles.subtitle}>{s.subtitle}</Small>
        {isOwner ? (
          <Pressable
            accessibilityRole="link"
            onPress={() => router.push('/invoices/settings')}
            style={styles.linkBtn}
          >
            <Small style={styles.linkText}>{s.billSettings}</Small>
          </Pressable>
        ) : null}

        {itemsFailed ? <Banner kind="error">{s.errors.loadItems}</Banner> : null}

        <DateField
          label={s.dateLabel}
          value={draft.date}
          max={today}
          placeholder={s.datePlaceholder}
          error={errors.date}
          onChange={(value) => {
            update({ date: value });
            setErrors((e) => ({ ...e, date: undefined }));
          }}
        />
        {dateIsOld ? <OldDateBanner onChange={() => undefined} /> : null}

        <MobileField
          label={s.phoneLabel}
          hint={s.phoneHint}
          value={draft.phone}
          onChangeText={(value) => {
            update({ phone: value });
            setErrors((e) => ({ ...e, phone: undefined }));
          }}
          prefix={false}
          error={errors.phone}
        />
        <TextField
          label={s.nameLabel}
          value={draft.name}
          onChangeText={(value) => update({ name: value })}
          maxLength={80}
        />

        <Heading level={3}>{s.itemsTitle}</Heading>
        {lines.length === 0 ? (
          <View style={[styles.card, styles.emptyCard]}>
            <View style={styles.emptyIcon}>
              <Icon name="plus" size={24} colour={colours.primary} />
            </View>
            <Body style={styles.lineName}>{s.emptyItems}</Body>
            <Small style={errors.lines ? styles.errorText : styles.muted}>
              {errors.lines ?? s.emptyItemsHint}
            </Small>
          </View>
        ) : (
          lines.map((line, index) => (
            <LineCard
              key={line.sellItemId}
              line={line}
              amount={amounts[index]}
              errors={errors.rows[index]}
              onRate={(value) => updateLine(index, { rate: value })}
              onQuantity={(value) => updateLine(index, { quantity: value })}
              onStep={(delta) => step(index, delta)}
              onRemove={() => removeWithUndo(index)}
            />
          ))
        )}
        {removed ? (
          <View style={styles.undoBar}>
            <Small style={styles.lineName}>{s.removedMessage}</Small>
            <Button label={s.undo} variant="link" onPress={undoRemove} />
          </View>
        ) : null}
        <Button label={s.addItem} variant="secondary" onPress={() => setAddVisible(true)} />

        {lines.length > 0 ? (
          <View style={styles.card}>
            <TotalsBlock
              totals={totals}
              taxEnabled={taxEnabled}
              taxRateLabel={taxRateLabel}
              gst={gst ? { half: gst.half, rateHalf: gstRateHalf } : null}
              note={gstCompositionNote}
            />
            {taxEnabled ? <Small style={styles.muted}>{s.taxNote(taxRateLabel)}</Small> : null}
          </View>
        ) : null}

        <View style={styles.card}>
          <Heading level={3}>{strings.invoice.payment.title}</Heading>
          <PaymentPicker
            allowUnpaid
            value={{ paid: draft.paid, mode: draft.mode, proofId: draft.proofId }}
            onChange={(next) => {
              update(next);
              setErrors((e) => ({ ...e, mode: undefined, proof: undefined }));
            }}
            modeError={errors.mode}
            proofError={errors.proof}
            proofRequired={requireProof}
          />
        </View>

        <Button label={s.review} variant="primary" onPress={goToReview} />
        <Button label={s.cancel} variant="secondary" onPress={() => setCancelVisible(true)} />
      </View>

      <AddItemSheet
        visible={addVisible}
        onClose={() => setAddVisible(false)}
        items={visibleItems}
        loaded={sellItems !== null}
        lines={lines}
        totalPaise={totals.total}
        onAdd={addItem}
        onSetQuantity={setItemQuantity}
        onRemove={removeItem}
      />

      <ConfirmDialog
        visible={cancelVisible}
        title={s.cancelTitle}
        body={s.cancelBody}
        confirmLabel={s.cancelYes}
        cancelLabel={s.cancelNo}
        onConfirm={cancelDraft}
        onCancel={() => setCancelVisible(false)}
      />
    </Screen>
  );
}

function Header({
  title,
  onBack,
  right,
}: {
  title: string;
  onBack: () => void;
  right?: React.ReactNode;
}) {
  return (
    <View style={styles.header}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Go back"
        onPress={onBack}
        style={styles.backBtn}
      >
        <Icon name="back" size={22} colour={colours.text} />
      </Pressable>
      <View style={styles.flex}>
        <Heading level={2}>{title}</Heading>
      </View>
      {right}
    </View>
  );
}

function OldDateBanner({ onChange }: { onChange: () => void }) {
  return (
    <View style={styles.failBox}>
      <Banner kind="warning">{s.oldDate}</Banner>
      <Pressable accessibilityRole="button" onPress={onChange} style={styles.linkBtn}>
        <Small style={styles.linkText}>{s.changeDate}</Small>
      </Pressable>
    </View>
  );
}

function SummaryRow({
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

function TotalsBlock({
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

function LineCard({
  line,
  amount,
  errors,
  onRate,
  onQuantity,
  onStep,
  onRemove,
}: {
  line: InvoiceLineDraft;
  amount: number;
  errors?: { quantity?: string; rate?: string };
  onRate: (value: string) => void;
  onQuantity: (value: string) => void;
  onStep: (delta: number) => void;
  onRemove: () => void;
}) {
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
    </View>
  );
}

function ResultView({
  invoice,
  already,
  onDone,
}: {
  invoice: Invoice;
  already: boolean;
  onDone: () => void;
}) {
  return (
    <View style={styles.page}>
      {already ? (
        <Banner kind="info">{s.already.banner}</Banner>
      ) : (
        <>
          <View style={styles.successIcon}>
            <Icon name="success" size={32} colour={colours.card} />
          </View>
          <Heading level={2}>{s.success.title}</Heading>
          <Body style={styles.muted}>{s.success.body}</Body>
        </>
      )}
      <InvoiceBody invoice={invoice} />
      <InvoiceActions invoice={invoice} />
      <Button
        label={already ? s.already.done : s.success.done}
        variant="primary"
        onPress={onDone}
      />
    </View>
  );
}

const styles = StyleSheet.create({
  loading: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colours.background,
  },
  page: { gap: spacing.md },
  flex: { flex: 1, minWidth: 0 },
  header: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  backBtn: {
    width: MIN_TOUCH_TARGET,
    height: MIN_TOUCH_TARGET,
    alignItems: 'center',
    justifyContent: 'center',
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
  },
  subtitle: { color: colours.muted },
  muted: { color: colours.muted },
  linkBtn: {
    minHeight: MIN_TOUCH_TARGET,
    minWidth: MIN_TOUCH_TARGET,
    justifyContent: 'center',
    alignSelf: 'flex-start',
  },
  linkText: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  card: {
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.lg,
    padding: spacing.md,
    gap: spacing.sm,
    backgroundColor: colours.card,
  },
  emptyCard: { alignItems: 'center', paddingVertical: spacing.xl },
  emptyIcon: {
    width: 48,
    height: 48,
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
    alignItems: 'center',
    justifyContent: 'center',
  },
  sectionTitle: { fontFamily: fonts.bodyExtraBold },
  // Item card, ~208px: 12 pad + 22 name + 8 + 13 label + 40 stepper + 8 + 13 label + 40 rate + 8 +
  // 24 bottom row + 12 pad (+ 4 border).
  compact: {
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    padding: spacing.md,
    gap: spacing.sm,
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
  undoBar: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
    paddingHorizontal: spacing.md,
    minHeight: MIN_TOUCH_TARGET,
    borderRadius: radii.md,
    backgroundColor: colours.mint,
  },
  lineName: { fontFamily: fonts.bodyExtraBold },
  errorText: { color: colours.danger, fontFamily: fonts.bodyExtraBold },
  stepperRow: { flexDirection: 'row', alignItems: 'flex-end', gap: spacing.sm },
  qtyWrap: { flex: 1, minWidth: 0 },
  stepBtn: {
    width: 48,
    height: 48,
    marginBottom: 2,
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
    alignItems: 'center',
    justifyContent: 'center',
  },
  totals: { gap: spacing.xs },
  totalRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: spacing.sm,
  },
  totalValue: { fontFamily: fonts.headingBold, fontSize: type.lg },
  removeBtn: {
    minHeight: MIN_TOUCH_TARGET,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
    alignSelf: 'flex-start',
  },
  removeText: { color: colours.danger, fontFamily: fonts.bodyExtraBold },
  failBox: { gap: spacing.xs },
  summaryRow: { gap: 2 },
  summaryValue: { flexDirection: 'row', alignItems: 'center', gap: spacing.md, flexWrap: 'wrap' },
  reviewLine: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    paddingVertical: spacing.xs,
  },
  sheetMessage: { marginBottom: spacing.lg },
  successIcon: {
    width: 56,
    height: 56,
    borderRadius: radii.pill,
    backgroundColor: colours.success,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
