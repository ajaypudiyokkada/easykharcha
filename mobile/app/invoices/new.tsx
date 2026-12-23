import { Redirect, useLocalSearchParams, useRouter } from 'expo-router';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Pressable,
  ScrollView,
  StyleSheet,
  useWindowDimensions,
  View,
} from 'react-native';

import { ApiError } from '../../src/api/client';
import type { Invoice, InvoiceSettings } from '../../src/api/invoices';
import type { SellItem } from '../../src/api/stock';
import { useAuth } from '../../src/auth/AuthContext';
import { can } from '../../src/auth/permissions';
import { formatBusinessDay } from '../../src/format';
import { gstSplit } from '../../src/invoices/gstMath';
import { ItemTiles } from '../../src/orders/ItemTiles';
import { OrderBar } from '../../src/orders/OrderBar';
import { useTapHint } from '../../src/orders/tapHint';
import {
  LineCard,
  TotalsBlock,
  WideLineRow,
  lineAmount,
  plainRate,
} from '../../src/invoices/billParts';
import { DateField } from '../../src/invoices/DateField';
import { InvoiceActions } from '../../src/invoices/InvoiceActions';
import { useWhatsAppAuto } from '../../src/invoices/useWhatsAppAuto';
import { InvoiceBody } from '../../src/invoices/InvoiceBody';
import { modeLabel, PaymentPicker } from '../../src/invoices/PaymentPicker';
import {
  hasSplitErrors,
  linesSummary,
  stillPaise,
  paymentBody,
  startSplit,
  validateSplit,
  type SplitErrors,
  type SplitPayment,
} from '../../src/invoices/splitPayment';
import { bodySignature, refusalMessage } from '../../src/invoices/refusal';
import {
  emptyDraft,
  invoiceDraftStorage,
  newIdempotencyKey,
  type InvoiceDraft,
  type InvoiceLineDraft,
} from '../../src/invoices/draft';
import { formatPaise, invoiceTotals, paiseToDecimal, parseScaled } from '../../src/invoices/money';
import {
  businessToday,
  isOldDate,
  isValidIsoDate,
  normaliseIndianMobile,
  quantityMilli,
  ratePaise,
} from '../../src/invoices/validate';
import { strings } from '../../src/strings';
import { colours, fonts, radii, spacing } from '../../src/theme/tokens';
import {
  Banner,
  Body,
  Button,
  ConfirmDialog,
  Heading,
  Icon,
  NoAccess,
  Screen,
  Sheet,
  Small,
  TextField,
  MobileField,
} from '../../src/ui';
import { AppShell } from '../../src/ui/AppShell';
import { MIN_TOUCH_TARGET } from '../../src/ui/constants';
import {
  contentWidthFor,
  ORDER_PANEL_THREE,
  ORDER_PANEL_TWO,
  orderLayoutFor,
  shellHasSideMenu,
} from '../../src/orders/orderLayout';

const s = strings.invoice;
const g = strings.gstInvoice;

type Stage =
  { kind: 'form' } | { kind: 'success'; invoice: Invoice } | { kind: 'already'; invoice: Invoice };

type FormErrors = {
  date?: string;
  phone?: string;
  name?: string;
  lines?: string;
  mode?: string;
  proof?: string;
  rows: Record<number, { quantity?: string; rate?: string }>;
};

const NO_ERRORS: FormErrors = { rows: {} };

export default function CreateInvoice() {
  const whatsappAuto = useWhatsAppAuto();
  const router = useRouter();
  const { width: windowWidth } = useWindowDimensions();
  // Same columns as New order: they follow the width the content really has.
  const layout = orderLayoutFor(contentWidthFor(windowWidth));
  const wide = layout !== 'phone';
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
  const [splitErrors, setSplitErrors] = useState<SplitErrors>({ lines: {} });
  const [sellItems, setSellItems] = useState<SellItem[] | null>(null);
  const [itemsFailed, setItemsFailed] = useState(false);
  const [settings, setSettings] = useState<InvoiceSettings | null>(null);
  const [saving, setSaving] = useState(false);
  const [failed, setFailed] = useState(false);
  const [gstError, setGstError] = useState<'setup' | 'rate' | null>(null);
  const [detailsOpen, setDetailsOpen] = useState(false);
  const [payOpen, setPayOpen] = useState(false);
  const [orderOpen, setOrderOpen] = useState(false);
  // Laptop order panel: the one item row that is open (Rate and Remove).
  const [openRow, setOpenRow] = useState<number | null>(null);
  const [popularIds, setPopularIds] = useState<number[]>([]);
  const [groupOrder, setGroupOrder] = useState<string[]>([]);
  const [tapHistory, setTapHistory] = useState<{ id: number; qty: number }[]>([]);
  const hint = useTapHint(strings.order.tap.firstAdd);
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
      step: 'form',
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

  // Popular: this business's top sellers (a failed read just means no Popular category).
  useEffect(() => {
    if (!business) return;
    authedFetch<{ item_ids: number[]; group_order?: string[] }>(
      `/businesses/${business.id}/orders/popular/`,
    )
      .then((res) => {
        setPopularIds(res.item_ids);
        setGroupOrder(res.group_order ?? []);
      })
      .catch(() => {
        setPopularIds([]);
        setGroupOrder([]);
      });
  }, [authedFetch, business?.id]); // eslint-disable-line react-hooks/exhaustive-deps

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

  // Step P1: the payment lines of a Paid bill. A changed total starts them again; the fallback is
  // memoised so the line keys (and the text fields) stay put between renders.
  const fallbackSplit = useMemo(() => startSplit(totals.total), [totals.total]);
  const splitNow: SplitPayment =
    draft?.split && draft.splitTotal === totals.total ? draft.split : fallbackSplit;
  const stillNow = draft?.paid ? stillPaise(totals.total, splitNow) : 0;
  const splitWords = {
    modeRequired: strings.invoice.payment.modeRequired,
    amountRequired: strings.invoice.payment.split.errors.amountRequired,
    receivedLess: strings.invoice.payment.split.errors.receivedLess,
    proofRequired: strings.invoice.payment.proofRequired,
    payerTooLong: strings.invoice.payment.split.errors.payerTooLong,
    stillToPay: (p: number) => strings.invoice.payment.split.stillToPay(formatPaise(p)),
    extraPaid: (p: number) => strings.invoice.payment.split.extraTitle(formatPaise(p)),
  };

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

  // One tap on a tile adds one unit.
  function tapAdd(item: SellItem) {
    addItem(item, 1);
    hint.onTap();
    setTapHistory((h) => [...h, { id: item.id, qty: 1 }]);
  }

  function undoLastAdd() {
    const last = tapHistory[tapHistory.length - 1];
    if (!last) return;
    setTapHistory((h) => h.slice(0, -1));
    setDraft((current) => {
      if (!current) return current;
      const at = current.lines.findIndex((l) => l.sellItemId === last.id);
      if (at < 0) return current;
      const left = (parseScaled(current.lines[at].quantity, 0) ?? 0) - last.qty;
      const next =
        left <= 0
          ? current.lines.filter((_, i) => i !== at)
          : current.lines.map((l, i) => (i === at ? { ...l, quantity: String(left) } : l));
      return { ...current, lines: next };
    });
    setErrors(NO_ERRORS);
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

  function trySave() {
    const found = validate();
    setErrors(found);
    const foundSplit = draft!.paid
      ? validateSplit(totals.total, splitNow, requireProof, splitWords, true)
      : { lines: {} };
    setSplitErrors(foundSplit);
    // A balance due needs somebody to collect it from.
    if (draft!.paid && stillNow > 0) {
      if (draft!.name.trim() === '') {
        found.name = strings.invoice.payment.split.nameForDue;
      }
      if (draft!.phone.trim() === '') {
        found.phone = strings.invoice.payment.split.phoneForDue;
      }
    }
    setErrors(found);
    if (hasErrors(found) || hasSplitErrors(foundSplit)) {
      // The bill details live in a sheet on a phone: open it so the error is seen.
      if (found.date || found.phone || found.name || found.mode || found.proof) {
        setDetailsOpen(true);
      }
      return;
    }
    createInvoice();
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
      update({
        proofId: null,
        split: {
          ...splitNow,
          lines: splitNow.lines.map((line) => ({ ...line, proofId: null })),
        },
        splitTotal: totals.total,
      });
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
        ...(draft.paid ? { payment: paymentBody(splitNow) } : {}),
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
          if (err instanceof ApiError && err.fieldErrors?.proof_id) {
            update({
              proofId: null,
              split: {
                ...splitNow,
                lines: splitNow.lines.map((line) => ({ ...line, proofId: null })),
              },
              splitTotal: totals.total,
            });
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

  // --- the form: same layout as New order (items on the left, the bill in a panel on the right) ---
  const counts = new Map(lines.map((l) => [l.sellItemId, parseScaled(l.quantity, 0) ?? 0]));
  const itemCount = [...counts.values()].reduce((sum, q) => sum + q, 0);
  const summaryText =
    lines.length === 0
      ? strings.order.tap.noneYet
      : `${strings.order.tap.items(itemCount)} · ${formatPaise(totals.total)}`;
  const paymentText = draft.paid
    ? stillNow > 0
      ? strings.invoice.payment.split.partPaidChip(formatPaise(stillNow))
      : strings.invoice.payment.paid
    : strings.invoice.payment.unpaid;

  const choosePayment = (paid: boolean) => {
    if (paid) {
      update({ paid: true });
      setPayOpen(true);
    } else {
      update({ paid: false, mode: '', proofId: null });
      setSplitErrors({ lines: {} });
    }
    setErrors((e) => ({ ...e, mode: undefined, proof: undefined }));
  };

  const picker = (
    <ItemTiles
      items={sellItems ?? []}
      popularIds={popularIds}
      counts={counts}
      onAdd={tapAdd}
      layout={layout}
      groupOrder={groupOrder}
      tipVisible={hint.tipVisible}
      onCloseTip={hint.close}
    />
  );

  const dateEl = (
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
  );
  const phoneEl = (
    <MobileField
      label={s.phoneLabel}
      hint={whatsappAuto ? strings.waBill.phoneHintAuto : s.phoneHint}
      value={draft.phone}
      onChangeText={(value) => {
        update({ phone: value });
        setErrors((e) => ({ ...e, phone: undefined }));
      }}
      prefix={false}
      error={errors.phone}
    />
  );
  const nameEl = (
    <TextField
      label={s.nameLabel}
      value={draft.name}
      onChangeText={(value) => {
        update({ name: value });
        setErrors((e) => ({ ...e, name: undefined }));
      }}
      maxLength={80}
      error={errors.name}
    />
  );
  const payChips = (
    <View style={styles.payRow}>
      <Small style={styles.muted}>{strings.invoice.payment.title}</Small>
      <View style={styles.chipRow}>
        {[false, true].map((paid) => (
          <Pressable
            key={String(paid)}
            accessibilityRole="button"
            accessibilityState={{ selected: draft.paid === paid }}
            onPress={() => choosePayment(paid)}
            style={[styles.chip, draft.paid === paid ? styles.chipOn : null]}
          >
            <Small style={[styles.chipText, draft.paid === paid ? styles.chipTextOn : null]}>
              {paid ? strings.invoice.payment.paid : strings.invoice.payment.unpaid}
            </Small>
          </Pressable>
        ))}
        {draft.paid ? (
          <Pressable
            accessibilityRole="button"
            onPress={() => setPayOpen(true)}
            style={styles.linkBtn}
          >
            <Small style={styles.linkText}>
              {linesSummary(
                splitNow.lines.map((line) => ({ mode: line.mode, amount: line.amount })),
                modeLabel,
                formatPaise,
              ) || s.editPayment}
            </Small>
          </Pressable>
        ) : null}
      </View>
      {errors.mode || errors.proof ? (
        <Small style={styles.errorText}>{errors.mode ?? errors.proof}</Small>
      ) : null}
    </View>
  );
  const detailsBlock = (
    <>
      <View style={styles.fieldsRow}>
        <View style={styles.third}>{dateEl}</View>
        <View style={styles.third}>{nameEl}</View>
        <View style={styles.third}>{phoneEl}</View>
      </View>
      {dateIsOld ? <OldDateBanner onChange={() => undefined} /> : null}
      {payChips}
    </>
  );

  const buildLinesBlock = (wideRows: boolean) => (
    <>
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
        lines.map((line, index) =>
          wideRows ? (
            <WideLineRow
              key={line.sellItemId}
              line={line}
              amount={amounts[index]}
              errors={errors.rows[index]}
              expanded={openRow === line.sellItemId}
              onToggle={() => setOpenRow(openRow === line.sellItemId ? null : line.sellItemId)}
              onRate={(value) => updateLine(index, { rate: value })}
              onQuantity={(value) => updateLine(index, { quantity: value })}
              onStep={(delta) => step(index, delta)}
              onRemove={() => removeWithUndo(index)}
            />
          ) : (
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
          ),
        )
      )}
      {removed ? (
        <View style={styles.undoBar}>
          <Small style={styles.lineName}>{s.removedMessage}</Small>
          <Button label={s.undo} variant="link" onPress={undoRemove} />
        </View>
      ) : null}
      {tapHistory.length > 0 ? (
        <Button label={strings.order.tap.undoLast} variant="secondary" onPress={undoLastAdd} />
      ) : null}
    </>
  );

  const totalsBlock =
    lines.length > 0 ? (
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
    ) : null;

  const gstBanner = gstError ? (
    <View style={styles.failBox}>
      <Banner kind="error">{gstError === 'setup' ? g.setupIncomplete : g.rateMissing}</Banner>
      {gstError === 'setup' ? (
        <Button
          label={g.goSettings}
          variant="secondary"
          onPress={() => router.push('/invoices/settings')}
        />
      ) : null}
    </View>
  ) : null;

  const saveLabel = saving
    ? s.savingInvoice
    : stillNow > 0 && draft.paid
      ? strings.invoice.payment.split.saveWithBalance(formatPaise(stillNow))
      : s.saveInvoice;
  const actionButtons = (afterPress?: () => void) => (
    <View style={styles.actionRow}>
      <View style={styles.actionCell}>
        <Button
          label={s.cancel}
          variant="outline"
          onPress={() => {
            afterPress?.();
            setCancelVisible(true);
          }}
          disabled={saving}
          compact
        />
      </View>
      <View style={styles.actionCell}>
        <Button
          label={saveLabel}
          variant="primary"
          onPress={() => {
            afterPress?.();
            trySave();
          }}
          disabled={saving}
          compact
        />
      </View>
    </View>
  );

  const toastView = hint.toast ? (
    <View accessibilityLiveRegion="polite" style={styles.toast}>
      <Small style={styles.toastText}>{hint.toast}</Small>
    </View>
  ) : null;

  const headerEl = (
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
  );
  const pageHead = (
    <>
      {headerEl}
      {wide ? <Small style={styles.subtitle}>{s.subtitle}</Small> : null}
      {itemsFailed ? <Banner kind="error">{s.errors.loadItems}</Banner> : null}
      {refusal ? <Banner kind="error">{refusal}</Banner> : null}
      {failed ? <Banner kind="error">{s.failed}</Banner> : null}
      {gstBanner}
    </>
  );

  const customerShown = draft.name.trim() || s.noCustomer;
  const detailsSummary = `${formatBusinessDay(draft.date)} · ${customerShown} · ${paymentText}`;

  const screen = (
    <Screen
      fit={wide}
      maxWidth={wide ? 1280 : undefined}
      bottomBar={
        wide ? undefined : (
          <>
            {toastView}
            <OrderBar
              summary={summaryText}
              actions={actionButtons()}
              stacked
              onOpen={() => setOrderOpen(true)}
            />
          </>
        )
      }
    >
      <View style={[styles.page, wide ? styles.pageFit : null]}>
        {wide ? null : pageHead}

        {wide ? (
          <View style={styles.wideForm}>
            <View style={styles.wideLeft}>
              {pageHead}
              {detailsBlock}
              <ScrollView style={styles.wideItems}>{picker}</ScrollView>
            </View>
            <View
              style={[
                styles.widePanel,
                { width: layout === 'three' ? ORDER_PANEL_THREE : ORDER_PANEL_TWO },
              ]}
            >
              {toastView}
              <ScrollView style={styles.flex} contentContainerStyle={styles.panelContent}>
                <Heading level={3}>{s.itemsTitle}</Heading>
                {buildLinesBlock(true)}
                {totalsBlock}
              </ScrollView>
              <View style={styles.panelFooter}>
                <Body style={styles.lineName}>{summaryText}</Body>
                {actionButtons()}
              </View>
            </View>
          </View>
        ) : (
          <>
            <Pressable
              accessibilityRole="button"
              accessibilityLabel={s.detailsTitle}
              onPress={() => setDetailsOpen(true)}
              style={styles.summaryLine}
            >
              <Body style={styles.lineName} numberOfLines={1}>
                {detailsSummary}
              </Body>
              <Icon name="chevronDown" size={20} colour={colours.muted} />
            </Pressable>
            {picker}
          </>
        )}
      </View>

      <Sheet visible={detailsOpen} onClose={() => setDetailsOpen(false)} title={s.detailsTitle}>
        <View style={styles.sheetGap}>
          {detailsBlock}
          {isOwner ? (
            <Pressable
              accessibilityRole="link"
              onPress={() => router.push('/invoices/settings')}
              style={styles.linkBtn}
            >
              <Small style={styles.linkText}>{s.billSettings}</Small>
            </Pressable>
          ) : null}
          <Button
            label={strings.order.tap.setupDone}
            variant="primary"
            onPress={() => setDetailsOpen(false)}
          />
        </View>
      </Sheet>

      <Sheet
        visible={payOpen}
        onClose={() => setPayOpen(false)}
        title={strings.invoice.payment.title}
      >
        <View style={styles.sheetGap}>
          <PaymentPicker
            allowUnpaid={false}
            value={{ paid: true, mode: draft.mode, proofId: draft.proofId }}
            onChange={(next) => {
              update(next);
              setErrors((e) => ({ ...e, mode: undefined, proof: undefined }));
            }}
            modeError={errors.mode}
            proofError={errors.proof}
            proofRequired={requireProof}
            split={{
              totalPaise: totals.total,
              value: splitNow,
              errors: splitErrors,
              onChange: (next) => {
                update({ split: next, splitTotal: totals.total });
                setSplitErrors({ lines: {} });
              },
              allowBalance: true,
              twoPerRow: false,
            }}
          />
          <Button
            label={strings.order.tap.setupDone}
            variant="primary"
            onPress={() => setPayOpen(false)}
          />
        </View>
      </Sheet>

      <Sheet
        visible={orderOpen && !wide}
        onClose={() => setOrderOpen(false)}
        title={strings.order.tap.orderTitle}
      >
        <View style={styles.sheetGap}>
          {buildLinesBlock(false)}
          {totalsBlock}
          {actionButtons(() => setOrderOpen(false))}
        </View>
      </Sheet>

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
  // The side menu shows on a desktop, like New order; a phone keeps the full-screen flow.
  return shellHasSideMenu(windowWidth) ? <AppShell active="sales">{screen}</AppShell> : screen;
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
  payRow: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: spacing.sm },
  sheetGap: { gap: spacing.md },
  chipRow: { flexDirection: 'row', flexWrap: 'wrap', alignItems: 'center', gap: spacing.sm },
  chip: {
    minHeight: MIN_TOUCH_TARGET,
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
    borderRadius: radii.pill,
    borderWidth: 2,
    borderColor: colours.mint,
    backgroundColor: colours.card,
  },
  chipOn: { backgroundColor: colours.primary, borderColor: colours.primary },
  chipText: { fontFamily: fonts.bodyExtraBold, color: colours.text },
  chipTextOn: { color: colours.card },
  summaryLine: {
    minHeight: MIN_TOUCH_TARGET,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
    paddingHorizontal: spacing.md,
    borderRadius: radii.sm,
    borderWidth: 2,
    borderColor: colours.mint,
    backgroundColor: colours.card,
  },
  actionRow: { flexDirection: 'row', gap: spacing.sm },
  actionCell: { flex: 1, minWidth: 0 },
  wideForm: { flex: 1, minHeight: 0, flexDirection: 'row', gap: spacing.lg },
  wideLeft: { flex: 1, minWidth: 0, minHeight: 0, gap: spacing.md },
  wideItems: { flex: 1, minWidth: 0 },
  widePanel: { gap: spacing.md, minHeight: 0 },
  pageFit: { flex: 1, minHeight: 0 },
  panelFooter: {
    gap: spacing.sm,
    paddingTop: spacing.sm,
    borderTopWidth: 2,
    borderTopColor: colours.mint,
  },
  toast: {
    marginHorizontal: spacing.sm,
    marginTop: spacing.sm,
    paddingVertical: spacing.sm,
    paddingHorizontal: spacing.md,
    borderRadius: radii.sm,
    backgroundColor: colours.text,
  },
  toastText: { color: colours.card, fontFamily: fonts.bodyBold },
  panels: { flex: 1, flexDirection: 'row', gap: spacing.lg, minHeight: 0 },
  panelContent: { gap: spacing.md, paddingBottom: spacing.md },
  side: { minHeight: 0, gap: spacing.md },
  sideActions: { gap: spacing.sm },
  fieldsRow: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  third: { flexGrow: 1, flexBasis: 180, minWidth: 160 },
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
  failBox: { gap: spacing.xs },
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
