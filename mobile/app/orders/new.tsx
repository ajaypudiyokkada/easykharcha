import { Redirect, useLocalSearchParams, useRouter } from 'expo-router';
import React, { type ReactNode, useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  ActivityIndicator,
  Pressable,
  ScrollView,
  StyleSheet,
  useWindowDimensions,
  View,
} from 'react-native';

import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { ApiError } from '../../src/api/client';
import type { Invoice } from '../../src/api/invoices';
import type { OpenOrderDetail, SentToKitchen } from '../../src/api/orders';
import type { SellItem } from '../../src/api/stock';
import { useAuth } from '../../src/auth/AuthContext';
import { can } from '../../src/auth/permissions';
import { AppShell } from '../../src/ui/AppShell';
import { useTapHint } from '../../src/orders/tapHint';
import { quietKitchenNotice } from '../../src/kitchen/kitchenStore';
import { ItemTiles } from '../../src/orders/ItemTiles';
import { gstSplit } from '../../src/invoices/gstMath';
import { AddItemSheet } from '../../src/invoices/AddItemSheet';
import {
  LineCard,
  WideLineRow,
  SummaryRow,
  TotalsBlock,
  lineAmount,
  plainRate,
} from '../../src/invoices/billParts';
import { newIdempotencyKey, type InvoiceLineDraft } from '../../src/invoices/draft';
import { InvoiceActions } from '../../src/invoices/InvoiceActions';
import { formatPaise, invoiceTotals, paiseToDecimal, parseScaled } from '../../src/invoices/money';
import { modeLabel, PaymentPicker, type PaymentValue } from '../../src/invoices/PaymentPicker';
import {
  hasSplitErrors,
  isFullyPaid,
  linesSummary,
  paymentBody,
  startSplit,
  validateSplit,
  type SplitErrors,
  type SplitPayment,
} from '../../src/invoices/splitPayment';
import { bodySignature, refusalMessage } from '../../src/invoices/refusal';
import { normaliseIndianMobile, quantityMilli, ratePaise } from '../../src/invoices/validate';
import { useSlipPrinter } from '../../src/orders/useSlipPrinter';
import type { TabSpec } from '../../src/api/tabs';
import { TabAddedLine } from '../../src/tabs/TabAddedLine';
import { useGuestTabsOn } from '../../src/tabs/useGuestTabsOn';
import { WhoseTabSheet } from '../../src/tabs/WhoseTabSheet';
import { TablePickerSheet } from '../../src/orders/TablePickerSheet';
import { getSessionTable, setSessionTable } from '../../src/orders/sessionTable';
import type { DiningTable } from '../../src/api/tables';
import {
  loadOrderPrefs,
  rememberOrder,
  saveOrderPrefs,
  type OrderPrefs,
  type OrderType,
} from '../../src/orders/prefs';
import { strings } from '../../src/strings';
import { colours, fonts, radii, spacing } from '../../src/theme/tokens';
import {
  Banner,
  Body,
  Button,
  ConfirmDialog,
  Heading,
  Icon,
  MobileField,
  NoAccess,
  Screen,
  Sheet,
  Small,
  TextField,
} from '../../src/ui';
import {
  contentWidthFor,
  ORDER_PANEL_THREE,
  ORDER_PANEL_TWO,
  orderLayoutFor,
  shellHasSideMenu,
  WORK_TWO_PANEL_MIN,
} from '../../src/orders/orderLayout';
import { MIN_TOUCH_TARGET, WORK_MAX_WIDTH } from '../../src/ui/constants';
import type { InvoiceSettings } from '../../src/api/invoices';

const s = strings.order;
const o = strings.openOrder;
const inv = strings.invoice;
const g = strings.gstInvoice;
const ORDER_TYPES: OrderType[] = ['dine_in', 'takeaway', 'delivery'];
const LABEL_MAX = 60;

type PlacedOrder = {
  order_id: number;
  order_label?: string;
  invoice_id: number;
  invoice_number: string;
  /** Empty when the invoice was made by billing an open order (its tokens were sent earlier). */
  token_id?: number;
  token_display?: string;
  token_business_day?: string;
};

type Stage =
  | { kind: 'form' }
  | { kind: 'payment' }
  | { kind: 'success'; placed: PlacedOrder }
  | { kind: 'sent'; sent: SentToKitchen; addon: boolean };

type Errors = {
  lines?: string;
  phone?: string;
  mode?: string;
  proof?: string;
  rows: Record<number, { quantity?: string; rate?: string }>;
};
const NO_ERRORS: Errors = { rows: {} };
const WIDE_MAX_WIDTH = 1280;
const START_PAYMENT: PaymentValue = { paid: true, mode: '', proofId: null };

export default function NewOrder() {
  const router = useRouter();
  const { status, user, businesses, authedFetch } = useAuth();
  const params = useLocalSearchParams<{
    returnTo?: string;
    orderId?: string;
    settle?: string;
    table?: string;
  }>();
  const business = businesses[0];
  const permissions = business?.permissions ?? [];
  // Open orders: ?orderId adds items to that open order; ?orderId&settle=1 is Bill & pay for it.
  const existingOrderId = params.orderId ? Number(params.orderId) : null;
  const settleMode = existingOrderId !== null && params.settle === '1';
  const addonMode = existingOrderId !== null && !settleMode;
  const canTakePay = can(permissions, 'sales.create');
  const presetTable = params.table ? Number(params.table) : null;
  const hubPath =
    params.returnTo === 'floor' || !canTakePay
      ? '/floor'
      : `/record-sale?returnTo=${params.returnTo === 'sales' ? 'sales' : 'home'}`;
  const exitPath = existingOrderId !== null ? `/orders/${existingOrderId}` : hubPath;

  const [prefs, setPrefs] = useState<OrderPrefs>({ labels: [], type: 'dine_in' });
  const [label, setLabel] = useState('');
  const [tables, setTables] = useState<DiningTable[]>([]);
  const [tableId, setTableId] = useState<number | null>(getSessionTable());
  const [pickerOpen, setPickerOpen] = useState(false);
  const [orderType, setOrderType] = useState<OrderType>('dine_in');
  const [lines, setLines] = useState<InvoiceLineDraft[]>([]);
  const [phone, setPhone] = useState('');
  const [name, setName] = useState('');
  const [payment, setPayment] = useState<PaymentValue>(START_PAYMENT);
  // Step P1: the payment lines (split payment, cash received, tip). Reset when the bill total changes.
  const [split, setSplit] = useState<SplitPayment>(() => startSplit(0));
  const [splitTotal, setSplitTotal] = useState(0);
  const [splitErrors, setSplitErrors] = useState<SplitErrors>({ lines: {} });
  const [stage, setStage] = useState<Stage>({ kind: 'form' });
  const [openOrder, setOpenOrder] = useState<OpenOrderDetail | null>(null);
  const [tokenWarn, setTokenWarn] = useState<string | null>(null);
  // Guest tabs: "Add to tab" saves the bill unpaid on a guest's tab instead of taking payment.
  const guestTabsOn = useGuestTabsOn();
  const [tabSheet, setTabSheet] = useState(false);
  const pendingTab = useRef<TabSpec | null>(null);
  const settleStarted = useRef(false);
  const [errors, setErrors] = useState<Errors>(NO_ERRORS);
  const [sellItems, setSellItems] = useState<SellItem[] | null>(null);
  const [itemsFailed, setItemsFailed] = useState(false);
  const [settings, setSettings] = useState<InvoiceSettings | null>(null);
  const [addVisible, setAddVisible] = useState(false);
  const [setupOpen, setSetupOpen] = useState(false);
  // Laptop order panel: the one item row that is open (Rate, note, Remove).
  const [openRow, setOpenRow] = useState<number | null>(null);
  const [orderOpen, setOrderOpen] = useState(false);
  const [discardVisible, setDiscardVisible] = useState(false);
  const [removed, setRemoved] = useState<{ line: InvoiceLineDraft; index: number } | null>(null);
  const [key, setKey] = useState(newIdempotencyKey);
  const [saving, setSaving] = useState(false);
  const [failedText, setFailedText] = useState<string | null>(null);
  const [refusal, setRefusal] = useState<string | null>(null);
  const [gstError, setGstError] = useState<'setup' | 'rate' | null>(null);
  // Step L2: columns follow the width the content really has (window minus the side menu).
  const { width: windowWidth } = useWindowDimensions();
  const layout = orderLayoutFor(contentWidthFor(windowWidth));
  const wide = layout !== 'phone'; // the order panel sits beside the items
  const [popularIds, setPopularIds] = useState<number[]>([]);
  const [groupOrder, setGroupOrder] = useState<string[]>([]);
  const hint = useTapHint(strings.order.tap.firstAdd);
  const slipPrinter = useSlipPrinter();
  const [tapHistory, setTapHistory] = useState<{ id: number; qty: number }[]>([]);
  const savingRef = useRef(false);
  const refusedSig = useRef<string | null>(null);

  useEffect(() => {
    if (!business) return;
    loadOrderPrefs(business.id).then((loaded) => {
      setPrefs(loaded);
      // A free table tapped on the Floor starts a dine-in order for that table.
      // An existing order keeps its own type (set when it loads), never the last New order choice.
      if (existingOrderId === null) setOrderType(presetTable !== null ? 'dine_in' : loaded.type);
      if (presetTable !== null) setTableId(presetTable);
    });
  }, [business?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  // The business's tables (none set up, or the call failing, simply means the free-text field).
  useEffect(() => {
    if (!business) return;
    authedFetch<DiningTable[]>(`/businesses/${business.id}/tables/`)
      .then(setTables)
      .catch(() => setTables([]));
  }, [authedFetch, business?.id]); // eslint-disable-line react-hooks/exhaustive-deps

  // Adding items or billing an existing open order: read it (its label, and for billing its lines).
  useEffect(() => {
    if (!business || existingOrderId === null) return;
    authedFetch<OpenOrderDetail>(`/businesses/${business.id}/orders/${existingOrderId}/`)
      .then((detail) => {
        setOpenOrder(detail);
        setOrderType(detail.order_type);
        if (!settleMode) return;
        // A takeaway or delivery order was opened with a name: it is the customer's name on the bill.
        if (detail.order_type !== 'dine_in' && detail.label) setName(detail.label);
        const merged = new Map<string, InvoiceLineDraft>();
        for (const item of detail.items) {
          if (item.status !== 'active') continue;
          const rate = plainRate(item.rate);
          const keyed = `${item.name}|${rate}`;
          const had = merged.get(keyed);
          const qty = (had ? (parseScaled(had.quantity, 0) ?? 0) : 0) + Number(item.quantity);
          merged.set(keyed, {
            sellItemId: had ? had.sellItemId : item.id,
            name: item.name,
            quantity: String(qty),
            rate,
          });
        }
        setLines([...merged.values()]);
      })
      .catch(() => setRefusal(strings.openOrder.loadFailed));
  }, [authedFetch, business?.id, existingOrderId, settleMode]); // eslint-disable-line react-hooks/exhaustive-deps

  // Bill & pay: once the order's lines are in, go straight to Take payment.
  useEffect(() => {
    if (!settleMode || settleStarted.current || lines.length === 0 || stage.kind !== 'form') return;
    settleStarted.current = true;
    takePayment();
  }, [lines.length, settleMode]); // eslint-disable-line react-hooks/exhaustive-deps

  useEffect(() => {
    if (!removed) return;
    const timer = setTimeout(() => setRemoved(null), 5000);
    return () => clearTimeout(timer);
  }, [removed]);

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

  // The same money rules as Create invoice: GST modes ignore the flat tax; the server judges the
  // final numbers.
  const requireProof = settings?.require_payment_proof === true;
  const gstMode = settings?.gst_mode ?? 'off';
  const gstRate = settings?.gst_food_rate ?? null;
  const taxEnabled = gstMode === 'off' && (settings?.invoice_tax_enabled ?? false);
  const taxRateText = settings?.invoice_tax_rate ?? '0';
  const taxRateHundredths = parseScaled(taxRateText, 2) ?? 0;
  const taxRateLabel = String(Number(taxRateText));
  const tableMode = orderType === 'dine_in' && tables.length > 0;
  const selectedTable = tableMode ? (tables.find((t) => t.id === tableId) ?? null) : null;
  const effectiveLabel =
    existingOrderId !== null && openOrder
      ? openOrder.label || s.defaultLabel
      : tableMode
        ? (selectedTable?.name ?? s.defaultLabel)
        : label.trim() || s.defaultLabel;
  // How this order starts: billing and adding items follow the open order; otherwise the business's
  // setting (a person who cannot take payment can only open orders).
  const openAllowed = settings?.open_orders_enabled === true;
  const askMode = canTakePay && openAllowed && settings?.default_order_mode === 'ask';
  const derivedFlow: 'prepaid' | 'open' = !canTakePay
    ? 'open'
    : openAllowed && settings?.default_order_mode === 'open'
      ? 'open'
      : 'prepaid';
  const flow: 'prepaid' | 'open' = settleMode
    ? 'prepaid'
    : addonMode
      ? 'open'
      : presetTable !== null && openAllowed && !askMode
        ? 'open'
        : derivedFlow;
  // "Ask every time": no question up front. The order screen ends with both buttons and the cashier
  // picks pay now or pay later there.
  const bothMode = askMode && !settleMode && !addonMode;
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

  if (status === 'bootstrapping') {
    return (
      <View style={styles.loading}>
        <ActivityIndicator color={colours.primary} />
      </View>
    );
  }
  if (status === 'signedOut' || !user) {
    return <Redirect href="/login" />;
  }
  if (!(canTakePay || can(permissions, 'orders.open')) || !business) {
    return (
      <Screen>
        <Header title={s.title} onBack={() => router.replace(hubPath)} />
        <NoAccess />
      </Screen>
    );
  }
  const businessId = business.id;

  function touch() {
    setFailedText(null);
    setRefusal(null);
  }

  function addItem(item: SellItem, quantity: number) {
    setLines((current) => {
      const existing = current.findIndex((l) => l.sellItemId === item.id);
      if (existing >= 0) {
        const qty = (parseScaled(current[existing].quantity, 0) ?? 0) + quantity;
        return current.map((l, i) => (i === existing ? { ...l, quantity: String(qty) } : l));
      }
      return [
        ...current,
        {
          sellItemId: item.id,
          name: item.name,
          quantity: String(quantity),
          rate: plainRate(item.selling_price),
        },
      ];
    });
    setErrors(NO_ERRORS);
    touch();
  }

  // One tap on a tile: the same add as the Add item sheet, one unit.
  function tapAdd(item: SellItem) {
    addItem(item, 1);
    hint.onTap();
    setTapHistory((h) => [...h, { id: item.id, qty: 1 }]);
  }

  function undoLastAdd() {
    const last = tapHistory[tapHistory.length - 1];
    if (!last) return;
    setTapHistory((h) => h.slice(0, -1));
    setLines((current) => {
      const at = current.findIndex((l) => l.sellItemId === last.id);
      if (at < 0) return current;
      const left = (parseScaled(current[at].quantity, 0) ?? 0) - last.qty;
      if (left <= 0) return current.filter((_, i) => i !== at);
      return current.map((l, i) => (i === at ? { ...l, quantity: String(left) } : l));
    });
    setErrors(NO_ERRORS);
  }

  function updateLine(index: number, patch: Partial<InvoiceLineDraft>) {
    setLines((current) => current.map((l, i) => (i === index ? { ...l, ...patch } : l)));
    touch();
  }

  function removeLine(index: number) {
    setLines((current) => current.filter((_, i) => i !== index));
    setErrors(NO_ERRORS);
  }

  function removeWithUndo(index: number) {
    const line = lines[index];
    if (!line) return;
    setRemoved({ line, index });
    removeLine(index);
  }

  function undoRemove() {
    if (!removed) return;
    const { line, index } = removed;
    setLines((current) => {
      if (current.some((l) => l.sellItemId === line.sellItemId)) return current;
      const next = [...current];
      next.splice(Math.min(index, next.length), 0, line);
      return next;
    });
    setRemoved(null);
  }

  function step(index: number, delta: number) {
    const current = parseScaled(lines[index].quantity, 0) ?? 0;
    updateLine(index, { quantity: String(Math.max(0, current + delta)) });
  }

  function validateItems(): Errors {
    const next: Errors = { rows: {} };
    if (lines.length === 0) next.lines = inv.errors.noItems;
    lines.forEach((line, index) => {
      const row: { quantity?: string; rate?: string } = {};
      if (quantityMilli(line) === null) row.quantity = inv.errors.quantity;
      if (ratePaise(line) === null) row.rate = inv.errors.rate;
      if (row.quantity || row.rate) next.rows[index] = row;
    });
    return next;
  }

  function validatePayment(): Errors {
    const next: Errors = { rows: {} };
    if (normaliseIndianMobile(phone) === null) next.phone = inv.errors.phone;
    return next;
  }

  const splitWords = {
    modeRequired: inv.payment.modeRequired,
    amountRequired: inv.payment.split.errors.amountRequired,
    receivedLess: inv.payment.split.errors.receivedLess,
    proofRequired: inv.payment.proofRequired,
    payerTooLong: inv.payment.split.errors.payerTooLong,
    stillToPay: (p: number) => inv.payment.split.stillToPay(formatPaise(p)),
    extraPaid: (p: number) => inv.payment.split.extraTitle(formatPaise(p)),
  };

  const hasErrors = (e: Errors) =>
    Boolean(e.lines || e.phone || e.mode || e.proof || Object.keys(e.rows).length > 0);

  function takePayment() {
    const found = validateItems();
    setErrors(found);
    if (hasErrors(found)) return;
    if (splitTotal !== totals.total) {
      setSplit(startSplit(totals.total));
      setSplitTotal(totals.total);
      setSplitErrors({ lines: {} });
    }
    setStage({ kind: 'payment' });
  }

  /** Back from Take payment: to the items, or (billing an open order) to the order itself. */
  function backFromPayment() {
    if (settleMode) router.replace(exitPath as never);
    else setStage({ kind: 'form' });
  }

  function cancel() {
    if (lines.length === 0 || settleMode) router.replace(exitPath as never);
    else setDiscardVisible(true);
  }

  /** A server 400 that names a field goes back to where it can be fixed. */
  function applyServerErrors(err: ApiError): boolean {
    const fields = err.fieldErrors ?? {};
    const next: Errors = { rows: {} };
    let backToForm = false;
    if (fields.items || fields.lines) {
      next.lines = inv.errors.noItems;
      backToForm = true;
    }
    if (fields.customer_phone) next.phone = inv.errors.phone;
    if (fields.payment_mode) next.mode = inv.payment.modeRequired;
    if (fields.proof_id) return false; // handled with the shared proof wording below
    for (const row of err.rowErrors ?? []) {
      const index = row.row - 1;
      const current = next.rows[index] ?? {};
      if (row.field === 'quantity') current.quantity = inv.errors.quantity;
      else if (row.field === 'rate') current.rate = inv.errors.rate;
      else continue;
      next.rows[index] = current;
      backToForm = true;
    }
    if (!hasErrors(next)) return false;
    setErrors(next);
    setStage({ kind: backToForm ? 'form' : 'payment' });
    return true;
  }

  async function placeOrder(confirmOpenTokens = false, tabSpec: TabSpec | null = null) {
    if (savingRef.current) return;
    const onTab = tabSpec ?? (confirmOpenTokens ? pendingTab.current : null);
    pendingTab.current = onTab;
    if (!onTab) {
      const found = validatePayment();
      setErrors(found);
      const foundSplit = validateSplit(totals.total, split, requireProof, splitWords);
      setSplitErrors(foundSplit);
      if (hasErrors(found) || hasSplitErrors(foundSplit)) return;
    }
    savingRef.current = true;
    setSaving(true);
    setFailedText(null);
    setRefusal(null);
    setGstError(null);
    let sentSig: string | null = null;
    const sentLabel = effectiveLabel;
    try {
      const phoneNormalised = normaliseIndianMobile(phone) ?? '';
      const payload = {
        ...(settleMode
          ? {}
          : {
              label: sentLabel,
              order_type: orderType,
              ...(selectedTable ? { table: selectedTable.id } : {}),
              items: lines.map((line) => ({
                sell_item: line.sellItemId,
                quantity: String(parseScaled(line.quantity, 0)),
                rate: paiseToDecimal(ratePaise(line) ?? 0),
                ...(line.note?.trim() ? { note: line.note.trim() } : {}),
              })),
            }),
        customer_name: name.trim(),
        ...(phoneNormalised ? { customer_phone: phoneNormalised } : {}),
        subtotal: paiseToDecimal(totals.subtotal),
        tax_amount: paiseToDecimal(totals.tax),
        total: paiseToDecimal(totals.total),
        ...(onTab ? { tab: onTab } : { payment: paymentBody(split) }),
      };
      // A retry of the same body reuses the key (so a lost reply can never make a second order); a
      // body changed after a refusal gets a new key.
      sentSig = bodySignature(payload);
      let useKey = key;
      if (refusedSig.current !== null && refusedSig.current !== sentSig) {
        useKey = newIdempotencyKey();
        setKey(useKey);
      }
      const endpoint = settleMode ? `orders/${existingOrderId}/settle/` : 'orders/prepaid/';
      const placed = await authedFetch<PlacedOrder>(`/businesses/${businessId}/${endpoint}`, {
        method: 'POST',
        body: {
          ...payload,
          idempotency_key: useKey,
          ...(settleMode && confirmOpenTokens ? { confirm_open_tokens: true } : {}),
        },
      });
      refusedSig.current = null;
      if (settleMode) {
        // The order is billed and closed; nothing about tables or recent names to remember.
      } else if (tableMode) {
        setSessionTable(selectedTable?.id ?? null);
        const kept = { ...prefs, type: orderType };
        setPrefs(kept);
        void saveOrderPrefs(businessId, kept);
      } else {
        const remembered = rememberOrder(prefs, sentLabel, orderType);
        setPrefs(remembered);
        void saveOrderPrefs(businessId, remembered);
      }
      quietKitchenNotice();
      setStage({ kind: 'success', placed });
      // Step F3: the print step opens by itself when the business asked for it (the browser still asks).
      if (!settleMode && settings?.auto_print_token && placed.token_id) {
        void slipPrinter(placed.order_id, placed.token_id);
      }
    } catch (err) {
      if (err instanceof ApiError && err.code === 'TOKENS_OPEN') {
        setTokenWarn(err.message);
      } else if (err instanceof ApiError && err.code === 'GST_SETUP_INCOMPLETE') {
        setGstError('setup');
      } else if (err instanceof ApiError && err.code === 'GST_RATE_MISSING') {
        setGstError('rate');
      } else if (err instanceof ApiError && err.code === 'KITCHEN_OFF') {
        setRefusal(err.message);
      } else if (err instanceof ApiError && err.status === 400 && applyServerErrors(err)) {
        // Shown on the field.
      } else {
        const message = refusalMessage(err, s.refusalPrefix);
        if (message) {
          if (err instanceof ApiError && err.fieldErrors?.proof_id) {
            setSplit((current) => ({
              ...current,
              lines: current.lines.map((line) => ({ ...line, proofId: null })),
            }));
          }
          refusedSig.current = sentSig;
          setRefusal(message);
        } else if (err instanceof ApiError && err.kind === 'server') {
          // A server error rolled everything back, so this is honestly "nothing saved".
          setFailedText(s.failedServer);
        } else {
          // The reply may have been lost after sending; the same key makes a retry safe.
          setFailedText(s.failedUnsure);
        }
      }
    } finally {
      savingRef.current = false;
      setSaving(false);
    }
  }

  /** Send to kitchen: a new open order (its first token) or an Add-on token for an existing one. */
  async function sendToKitchen() {
    if (savingRef.current) return;
    const found = validateItems();
    setErrors(found);
    if (hasErrors(found)) return;
    savingRef.current = true;
    setSaving(true);
    setFailedText(null);
    setRefusal(null);
    try {
      const items = lines.map((line) => ({
        sell_item: line.sellItemId,
        quantity: String(parseScaled(line.quantity, 0)),
        rate: paiseToDecimal(ratePaise(line) ?? 0),
        ...(line.note?.trim() ? { note: line.note.trim() } : {}),
      }));
      const body = addonMode
        ? { items, idempotency_key: key }
        : {
            label: effectiveLabel,
            order_type: orderType,
            ...(selectedTable ? { table: selectedTable.id } : {}),
            items,
            idempotency_key: key,
          };
      const path = addonMode ? `orders/${existingOrderId}/items/` : 'orders/open/';
      const sent = await authedFetch<SentToKitchen>(`/businesses/${businessId}/${path}`, {
        method: 'POST',
        body,
      });
      if (!addonMode) {
        if (tableMode) {
          setSessionTable(selectedTable?.id ?? null);
          const kept = { ...prefs, type: orderType };
          setPrefs(kept);
          void saveOrderPrefs(businessId, kept);
        } else {
          const remembered = rememberOrder(prefs, effectiveLabel, orderType);
          setPrefs(remembered);
          void saveOrderPrefs(businessId, remembered);
        }
      }
      quietKitchenNotice();
      setStage({ kind: 'sent', sent, addon: addonMode });
      if (settings?.auto_print_token) void slipPrinter(sent.order_id, sent.token_id);
    } catch (err) {
      if (err instanceof ApiError && err.status === 400 && applyServerErrors(err)) {
        // Shown on the field.
      } else {
        const message = refusalMessage(err, s.refusalPrefix);
        if (message) {
          // A refused body is changed before the next try, so it gets a fresh key.
          setKey(newIdempotencyKey());
          setRefusal(message);
        } else if (err instanceof ApiError && err.kind === 'server') {
          setFailedText(strings.openOrder.sendFailed);
        } else {
          // The reply may have been lost after sending; the same key makes a retry safe.
          setFailedText(strings.openOrder.sendUnsure);
        }
      }
    } finally {
      savingRef.current = false;
      setSaving(false);
    }
  }

  function startAnother() {
    setLines([]);
    setTapHistory([]);
    setLabel('');
    setPhone('');
    setName('');
    setPayment(START_PAYMENT);
    setSplit(startSplit(0));
    setSplitTotal(0);
    setSplitErrors({ lines: {} });
    setErrors(NO_ERRORS);
    setFailedText(null);
    setRefusal(null);
    setGstError(null);
    refusedSig.current = null;
    setKey(newIdempotencyKey());
    setStage({ kind: 'form' });
  }

  if (stage.kind === 'sent') {
    return (
      <Screen>
        <SentView
          sent={stage.sent}
          addon={stage.addon}
          onViewOrder={() => router.replace(`/orders/${stage.sent.order_id}` as never)}
          onAddItems={() => router.replace(`/orders/new?orderId=${stage.sent.order_id}` as never)}
          onNewOrder={startAnother}
          onExit={() => router.replace((stage.addon ? exitPath : hubPath) as never)}
        />
      </Screen>
    );
  }

  if (stage.kind === 'success') {
    return (
      <Screen>
        <SuccessView
          placed={stage.placed}
          onViewInvoice={() => router.push(`/invoices/${stage.placed.invoice_id}`)}
          onExit={() => router.replace(hubPath)}
          onNewOrder={startAnother}
        />
      </Screen>
    );
  }

  if (stage.kind === 'payment') {
    const inShell = (screen: React.ReactElement) =>
      shellHasSideMenu(windowWidth) ? <AppShell active="sales">{screen}</AppShell> : screen;
    const payTwoPanel = contentWidthFor(windowWidth) >= WORK_TWO_PANEL_MIN;
    const payHeader = <Header title={s.paymentTitle} onBack={backFromPayment} />;
    const payNotices = (
      <>
        <ConfirmDialog
          visible={tokenWarn !== null}
          title={o.billWarnTitle}
          body={tokenWarn ?? ''}
          confirmLabel={o.billAnyway}
          cancelLabel={o.wait}
          onConfirm={() => {
            setTokenWarn(null);
            void placeOrder(true);
          }}
          onCancel={() => setTokenWarn(null)}
        />
        <WhoseTabSheet
          visible={tabSheet}
          busy={saving}
          onClose={() => setTabSheet(false)}
          onConfirm={(spec) => {
            setTabSheet(false);
            void placeOrder(false, spec);
          }}
        />
        {refusal ? (
          <View style={styles.failBox}>
            <Banner kind="error">{refusal}</Banner>
            <Small>{inv.refusal.fixAndRetry}</Small>
          </View>
        ) : null}
        {failedText ? (
          <View style={styles.failBox}>
            <Banner kind="error">{failedText}</Banner>
            <Button
              label={s.tryAgain}
              variant="secondary"
              onPress={() => placeOrder(false, pendingTab.current)}
              disabled={saving}
            />
          </View>
        ) : null}
      </>
    );
    const payButtons = (
      <>
        {gstError ? (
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
        ) : null}
        <Button
          label={
            settleMode ? (saving ? o.completing : o.completeBill) : saving ? s.placing : s.place
          }
          variant="primary"
          onPress={() => placeOrder()}
          disabled={saving || !isFullyPaid(totals.total, split)}
        />
        {guestTabsOn ? (
          <Button
            label={strings.tabs.addToTab}
            variant="outline"
            onPress={() => setTabSheet(true)}
            disabled={saving}
          />
        ) : null}
        <Button label={s.back} variant="secondary" onPress={backFromPayment} disabled={saving} />
      </>
    );
    const customerCard = (
      <>
        <View style={styles.card}>
          <Heading level={3}>{s.customerHeading}</Heading>
          <MobileField
            label={inv.phoneLabel}
            hint={inv.phoneHint}
            value={phone}
            onChangeText={(value) => {
              setPhone(value);
              setErrors((e) => ({ ...e, phone: undefined }));
              touch();
            }}
            prefix={false}
            error={errors.phone}
          />
          <TextField label={inv.nameLabel} value={name} onChangeText={setName} maxLength={80} />
        </View>
      </>
    );
    const payCard = (
      <>
        <View style={styles.card}>
          <Heading level={3}>{inv.payment.title}</Heading>
          <PaymentPicker
            allowUnpaid={false}
            value={payment}
            onChange={(next) => {
              setPayment(next);
              touch();
            }}
            proofRequired={requireProof}
            split={{
              totalPaise: totals.total,
              value: split,
              errors: splitErrors,
              onChange: (next) => {
                setSplit(next);
                setSplitErrors({ lines: {} });
                touch();
              },
              twoPerRow: payTwoPanel,
            }}
          />
          {split.lines.every((line) => line.mode !== '') && split.lines.length > 1 ? (
            <Small style={styles.muted}>
              {linesSummary(
                split.lines.map((line) => ({ mode: line.mode, amount: line.amount })),
                modeLabel,
                formatPaise,
              )}
            </Small>
          ) : null}
        </View>
      </>
    );

    if (payTwoPanel) {
      // Desktop (docs/design/LAYOUT.md): the order and customer on the left; payment, totals and the
      // main button on the right, with the buttons pinned so they never sit below the fold.
      const summaryCard = (
        <View style={styles.card}>
          <SummaryRow
            label={s.orderRow}
            value={`${effectiveLabel} · ${s.types[orderType]}`}
            action={
              settleMode
                ? undefined
                : { label: inv.reviewScreen.change, onPress: () => setStage({ kind: 'form' }) }
            }
          />
          {gstMode !== 'off' ? (
            <SummaryRow
              label={inv.reviewScreen.title}
              value={gstMode === 'bill_of_supply' ? g.billOfSupply : g.taxInvoice}
            />
          ) : null}
          {lines.map((line, index) => (
            <View key={line.sellItemId} style={styles.reviewLine}>
              <View style={styles.flex}>
                <Body style={styles.bold}>{line.name}</Body>
                <Small style={styles.muted}>
                  {line.quantity} × {formatPaise(ratePaise(line) ?? 0)}
                  {line.note?.trim() ? ` · ${line.note.trim()}` : ''}
                </Small>
              </View>
              <Body style={styles.bold}>{formatPaise(amounts[index])}</Body>
            </View>
          ))}
        </View>
      );
      return inShell(
        <Screen fit maxWidth={WORK_MAX_WIDTH}>
          {payHeader}
          {settleMode ? <Small style={styles.muted}>{s.paymentSubtitleOpen}</Small> : null}
          {payNotices}
          <View style={styles.panels}>
            <ScrollView style={styles.flex} contentContainerStyle={styles.panelContent}>
              {summaryCard}
              {customerCard}
            </ScrollView>
            <View style={[styles.side, { width: ORDER_PANEL_THREE }]}>
              <ScrollView style={styles.flex} contentContainerStyle={styles.panelContent}>
                <View style={styles.card}>
                  <TotalsBlock
                    totals={totals}
                    taxEnabled={taxEnabled}
                    taxRateLabel={taxRateLabel}
                    gst={gst ? { half: gst.half, rateHalf: gstRateHalf } : null}
                    note={gstCompositionNote}
                  />
                </View>
                {payCard}
              </ScrollView>
              <View style={styles.sideActions}>{payButtons}</View>
            </View>
          </View>
        </Screen>,
      );
    }

    return inShell(
      <Screen>
        <View style={styles.page}>
          {payHeader}
          <Small style={styles.muted}>
            {settleMode ? s.paymentSubtitleOpen : s.paymentSubtitle}
          </Small>

          {payNotices}
          <View style={styles.card}>
            <SummaryRow
              label={s.orderRow}
              value={`${effectiveLabel} · ${s.types[orderType]}`}
              action={
                settleMode
                  ? undefined
                  : { label: inv.reviewScreen.change, onPress: () => setStage({ kind: 'form' }) }
              }
            />
            {gstMode !== 'off' ? (
              <SummaryRow
                label={inv.reviewScreen.title}
                value={gstMode === 'bill_of_supply' ? g.billOfSupply : g.taxInvoice}
              />
            ) : null}
            {lines.map((line, index) => (
              <View key={line.sellItemId} style={styles.reviewLine}>
                <View style={styles.flex}>
                  <Body style={styles.bold}>{line.name}</Body>
                  <Small style={styles.muted}>
                    {line.quantity} × {formatPaise(ratePaise(line) ?? 0)}
                    {line.note?.trim() ? ` · ${line.note.trim()}` : ''}
                  </Small>
                </View>
                <Body style={styles.bold}>{formatPaise(amounts[index])}</Body>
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

          {customerCard}
          {payCard}
          {payButtons}
        </View>
      </Screen>,
    );
  }

  const counts = new Map(lines.map((l) => [l.sellItemId, parseScaled(l.quantity, 0) ?? 0]));
  const itemCount = [...counts.values()].reduce((sum, q) => sum + q, 0);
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

  // Pay now takes payment first; an open order is sent to the kitchen and billed later.
  const sendMode = flow === 'open';
  const sendLabel = saving ? o.sending : o.sendToKitchen;
  const primaryLabel = sendMode ? sendLabel : s.takePayment;
  const primaryAction = sendMode ? sendToKitchen : takePayment;
  const primaryDisabled = lines.length === 0 || saving;
  // With both choices open, a table order leads with Send to kitchen and a counter order with Take
  // payment. The two buttons show once there is an item.
  const showBoth = bothMode && lines.length > 0;
  const sendFirst = tableMode;
  const actionButtons = (afterPress?: () => void) => {
    const press = (fn: () => void) => () => {
      afterPress?.();
      fn();
    };
    if (!showBoth) {
      return (
        <Button
          label={bothMode ? s.takePayment : primaryLabel}
          variant="primary"
          onPress={press(bothMode ? takePayment : primaryAction)}
          disabled={primaryDisabled}
        />
      );
    }
    const send = (
      <View key="send" style={styles.actionCell}>
        <Button
          label={sendLabel}
          variant={sendFirst ? 'primary' : 'outline'}
          onPress={press(sendToKitchen)}
          disabled={saving}
          compact
        />
      </View>
    );
    const pay = (
      <View key="pay" style={styles.actionCell}>
        <Button
          label={s.takePayment}
          variant={sendFirst ? 'outline' : 'primary'}
          onPress={press(takePayment)}
          disabled={saving}
          compact
        />
      </View>
    );
    return <View style={styles.actionRow}>{[send, pay]}</View>;
  };

  // Order type and table (or name): inline on wide screens, in a small sheet on a phone.
  const setupBlock = (
    <>
      <Small style={styles.muted}>{s.typeLabel}</Small>
      <View style={styles.chipRow}>
        {ORDER_TYPES.map((value) => (
          <Pressable
            key={value}
            accessibilityRole="button"
            accessibilityLabel={s.types[value]}
            onPress={() => setOrderType(value)}
            style={[styles.chip, orderType === value ? styles.chipOn : null]}
          >
            <Small style={[styles.chipText, orderType === value ? styles.chipTextOn : null]}>
              {s.types[value]}
            </Small>
          </Pressable>
        ))}
      </View>

      {tableMode ? (
        <View style={styles.gap}>
          <Small style={styles.muted}>{s.tableLabel}</Small>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={`${s.tableLabel}: ${selectedTable?.name ?? s.noTable}`}
            onPress={() => {
              setSetupOpen(false);
              setPickerOpen(true);
            }}
            style={styles.dropdown}
          >
            <Body style={styles.bold}>{selectedTable?.name ?? s.noTable}</Body>
            <Icon name="chevronDown" size={20} colour={colours.muted} />
          </Pressable>
        </View>
      ) : (
        <>
          <TextField
            label={orderType === 'dine_in' ? s.labelLabel : s.nameOptional}
            value={label}
            onChangeText={(value) => setLabel(value.slice(0, LABEL_MAX))}
            placeholder={orderType === 'dine_in' ? s.labelPlaceholder : s.namePlaceholder}
            maxLength={LABEL_MAX}
          />
          {prefs.labels.length > 0 ? (
            <View style={styles.chipRow}>
              {prefs.labels.map((recent) => (
                <Pressable
                  key={recent}
                  accessibilityRole="button"
                  accessibilityLabel={recent}
                  onPress={() => setLabel(recent)}
                  style={[styles.chip, label === recent ? styles.chipOn : null]}
                >
                  <Small style={[styles.chipText, label === recent ? styles.chipTextOn : null]}>
                    {recent}
                  </Small>
                </Pressable>
              ))}
            </View>
          ) : null}
        </>
      )}
    </>
  );

  // The order's lines (and Undo last, only when there is something to undo), used beside the tiles on
  // wide screens and inside the order sheet on a phone.
  const buildLinesBlock = (wideRows: boolean) => (
    <>
      {lines.length === 0 ? (
        <View style={[styles.card, styles.emptyCard]}>
          <View style={styles.emptyIcon}>
            <Icon name="plus" size={24} colour={colours.primary} />
          </View>
          <Body style={styles.bold}>{inv.emptyItems}</Body>
          <Small style={errors.lines ? styles.errorText : styles.muted}>
            {errors.lines ?? inv.emptyItemsHint}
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
              onNote={(value) => updateLine(index, { note: value })}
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
              onNote={(value) => updateLine(index, { note: value })}
            />
          ),
        )
      )}
      {removed ? (
        <View style={styles.undoBar}>
          <Small style={styles.bold}>{inv.removedMessage}</Small>
          <Button label={inv.undo} variant="link" onPress={undoRemove} />
        </View>
      ) : null}
      {tapHistory.length > 0 ? (
        <Button label={strings.order.tap.undoLast} variant="secondary" onPress={undoLastAdd} />
      ) : null}
    </>
  );

  const orderLinesBlock = buildLinesBlock(false);
  const wideLinesBlock = buildLinesBlock(true);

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
      </View>
    ) : null;

  // Laptop: the items scroll; the count/total line and the buttons stay pinned at the bottom.
  const orderPanelBody = (
    <>
      <Heading level={3}>{inv.itemsTitle}</Heading>
      {wideLinesBlock}
      <Button label={inv.addItem} variant="secondary" onPress={() => setAddVisible(true)} />
      {totalsBlock}
      {bothMode ? null : (
        <Small style={styles.muted}>{sendMode ? o.openLine : s.prepaidLine}</Small>
      )}
    </>
  );
  const orderPanelFooter = (
    <>
      <View style={styles.footerSummary}>
        <Body style={styles.bold}>
          {lines.length === 0
            ? strings.order.tap.noneYet
            : `${strings.order.tap.items(itemCount)} · ${formatPaise(totals.total)}`}
        </Body>
      </View>
      {actionButtons()}
      <Button label={s.cancel} variant="secondary" onPress={cancel} />
    </>
  );

  const toastView = hint.toast ? (
    <View accessibilityLiveRegion="polite" style={styles.toast}>
      <Small style={styles.toastText}>{hint.toast}</Small>
    </View>
  ) : null;

  const setupSummary = `${s.types[orderType]} · ${
    tableMode ? (selectedTable?.name ?? s.noTable) : effectiveLabel
  }`;

  const pageHead = (
    <>
      <Header title={addonMode ? o.addItemsTitle(effectiveLabel) : s.title} onBack={cancel} />
      {wide ? (
        <Small style={styles.muted}>
          {bothMode ? o.askSubtitle : sendMode ? o.subtitle : s.subtitle}
        </Small>
      ) : null}
      {itemsFailed ? <Banner kind="error">{inv.errors.loadItems}</Banner> : null}
      {(sendMode || bothMode) && refusal ? <Banner kind="error">{refusal}</Banner> : null}
      {(sendMode || bothMode) && failedText ? <Banner kind="error">{failedText}</Banner> : null}
      {!canTakePay && settings && !openAllowed ? <Banner kind="warning">{o.offNote}</Banner> : null}
    </>
  );

  // --- the form ---
  const screen = (
    <Screen
      fit={wide}
      maxWidth={wide ? WIDE_MAX_WIDTH : undefined}
      bottomBar={
        wide ? undefined : (
          <>
            {toastView}
            <OrderBar
              summary={
                lines.length === 0
                  ? strings.order.tap.noneYet
                  : `${strings.order.tap.items(itemCount)} · ${formatPaise(totals.total)}`
              }
              actions={actionButtons()}
              stacked={showBoth}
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
              {addonMode ? null : setupBlock}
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
                {orderPanelBody}
              </ScrollView>
              <View style={styles.panelFooter}>{orderPanelFooter}</View>
            </View>
          </View>
        ) : (
          <>
            {addonMode ? null : (
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={strings.order.tap.setupTitle}
                onPress={() => setSetupOpen(true)}
                style={styles.summaryLine}
              >
                <Body style={styles.bold} numberOfLines={1}>
                  {setupSummary}
                </Body>
                <Icon name="chevronDown" size={20} colour={colours.muted} />
              </Pressable>
            )}
            {picker}
          </>
        )}
      </View>

      <Sheet
        visible={setupOpen}
        onClose={() => setSetupOpen(false)}
        title={strings.order.tap.setupTitle}
      >
        <View style={styles.gap}>
          {setupBlock}
          <Button
            label={strings.order.tap.setupDone}
            variant="primary"
            onPress={() => setSetupOpen(false)}
          />
        </View>
      </Sheet>

      <Sheet
        visible={orderOpen && !wide}
        onClose={() => setOrderOpen(false)}
        title={strings.order.tap.orderTitle}
      >
        <View style={styles.gap}>
          {orderLinesBlock}
          {totalsBlock}
          {actionButtons(() => setOrderOpen(false))}
        </View>
      </Sheet>

      <AddItemSheet
        visible={addVisible}
        onClose={() => setAddVisible(false)}
        items={sellItems ?? []}
        loaded={sellItems !== null}
        lines={lines}
        totalPaise={totals.total}
        onAdd={addItem}
        onSetQuantity={(item, quantity) => {
          const index = lines.findIndex((l) => l.sellItemId === item.id);
          if (index >= 0) updateLine(index, { quantity: String(quantity) });
        }}
        onRemove={(item) => {
          const index = lines.findIndex((l) => l.sellItemId === item.id);
          if (index >= 0) removeLine(index);
        }}
      />

      <TablePickerSheet
        visible={pickerOpen}
        onClose={() => setPickerOpen(false)}
        tables={tables}
        value={tableId}
        onPick={setTableId}
      />

      <ConfirmDialog
        visible={discardVisible}
        title={s.discardTitle}
        body={s.discardBody}
        confirmLabel={s.discardYes}
        cancelLabel={s.discardNo}
        onConfirm={() => {
          setDiscardVisible(false);
          router.replace(hubPath);
        }}
        onCancel={() => setDiscardVisible(false)}
      />
    </Screen>
  );
  // On desktop the side menu is shown, with New order highlighted; a phone keeps this full-screen flow
  // without the bottom tab bar (the order bar sits there).
  return shellHasSideMenu(windowWidth) ? <AppShell active="sales">{screen}</AppShell> : screen;
}

/** Phone only: always visible at the bottom. The left part opens the order; the button takes payment. */
function OrderBar({
  summary,
  actions,
  stacked,
  onOpen,
}: {
  summary: string;
  actions: ReactNode;
  stacked: boolean;
  onOpen: () => void;
}) {
  const insets = useSafeAreaInsets();
  return (
    <View
      style={[
        styles.stickyBar,
        stacked ? styles.stickyStacked : null,
        { paddingBottom: spacing.sm + insets.bottom },
      ]}
    >
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={summary}
        onPress={onOpen}
        style={styles.stickyLeft}
      >
        <Body style={styles.bold} numberOfLines={1}>
          {summary}
        </Body>
        <Icon name="chevronDown" size={20} colour={colours.muted} />
      </Pressable>
      <View style={stacked ? styles.stickyButtonFull : styles.stickyButton}>{actions}</View>
    </View>
  );
}

function Header({ title, onBack }: { title: string; onBack: () => void }) {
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
    </View>
  );
}

function SentView({
  sent,
  addon,
  onViewOrder,
  onAddItems,
  onNewOrder,
  onExit,
}: {
  sent: SentToKitchen;
  addon: boolean;
  onViewOrder: () => void;
  onAddItems: () => void;
  onNewOrder: () => void;
  onExit: () => void;
}) {
  const printSlip = useSlipPrinter();
  const [slipError, setSlipError] = useState<string | null>(null);
  return (
    <View style={styles.page}>
      <Header title={s.title} onBack={onExit} />
      <View style={styles.successIcon}>
        <Icon name="success" size={32} colour={colours.card} />
      </View>
      <Heading level={2}>{o.sentTitle}</Heading>
      <Body style={styles.tokenNumber} accessibilityLabel={sent.token_display}>
        {sent.token_display}
      </Body>
      <Body style={styles.muted}>
        {addon
          ? o.addonSentBody(sent.token_display, sent.order_label)
          : o.sentBody(sent.token_display, sent.order_label)}
      </Body>
      {slipError ? <Banner kind="error">{slipError}</Banner> : null}
      <Button
        label={strings.orderBits.printSlip}
        variant="secondary"
        onPress={async () => setSlipError(await printSlip(sent.order_id, sent.token_id))}
      />
      <Button label={o.viewOrder} variant="primary" onPress={onViewOrder} />
      <Button label={o.addItems} variant="secondary" onPress={onAddItems} />
      <Button label={o.newOrder} variant="secondary" onPress={onNewOrder} />
      <Button label={s.done} variant="secondary" onPress={onExit} />
    </View>
  );
}

function SuccessView({
  placed,
  onViewInvoice,
  onNewOrder,
  onExit,
}: {
  placed: PlacedOrder;
  onViewInvoice: () => void;
  onNewOrder: () => void;
  onExit: () => void;
}) {
  const router = useRouter();
  const { authedFetch, businesses } = useAuth();
  const businessId = businesses[0]?.id;
  const permissions = businesses[0]?.permissions ?? [];
  const printSlip = useSlipPrinter();
  const [slipError, setSlipError] = useState<string | null>(null);
  // "Send bill" is the shared bill action, which needs the full invoice.
  const [invoice, setInvoice] = useState<Invoice | null>(null);
  const [billFailed, setBillFailed] = useState(false);
  useEffect(() => {
    if (!businessId) return;
    authedFetch<Invoice>(`/businesses/${businessId}/invoices/${placed.invoice_id}/`)
      .then(setInvoice)
      .catch(() => setBillFailed(true));
  }, [authedFetch, businessId, placed.invoice_id]);

  return (
    <View style={styles.page}>
      <Header title={s.title} onBack={onExit} />
      <View style={styles.successIcon}>
        <Icon name="success" size={32} colour={colours.card} />
      </View>
      <Heading level={2}>
        {invoice?.tab_info ? strings.tabs.addedTitle : placed.token_id ? s.placed : o.billedTitle}
      </Heading>
      {placed.token_id ? (
        <Body style={styles.tokenNumber} accessibilityLabel={placed.token_display}>
          {placed.token_display}
        </Body>
      ) : null}
      {placed.order_label ? <Body style={styles.bold}>{placed.order_label}</Body> : null}
      {invoice?.tab_info ? (
        <TabAddedLine invoice={invoice} />
      ) : (
        <Body style={styles.muted}>{placed.token_id ? s.placedBody : o.billedBody}</Body>
      )}
      {billFailed ? <Banner kind="warning">{s.billLoadFailed}</Banner> : null}
      {invoice ? <InvoiceActions invoice={invoice} /> : null}
      {slipError ? <Banner kind="error">{slipError}</Banner> : null}
      {placed.token_id ? (
        <Button
          label={strings.orderBits.printSlip}
          variant="secondary"
          onPress={async () =>
            setSlipError(await printSlip(placed.order_id, placed.token_id as number))
          }
        />
      ) : null}
      {!placed.token_id ? null : can(permissions, 'kitchen.use') ? (
        <Button
          label={strings.orderBits.viewInKitchen}
          variant="secondary"
          onPress={() => router.push('/kitchen')}
        />
      ) : can(permissions, 'floor.view') ? (
        <Button
          label={strings.orderBits.viewOnFloor}
          variant="secondary"
          onPress={() => router.push('/floor')}
        />
      ) : null}
      <Button label={s.viewInvoice} variant="secondary" onPress={onViewInvoice} />
      <Button label={s.newOrder} variant="primary" onPress={onNewOrder} />
      <Button label={s.done} variant="secondary" onPress={onExit} />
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
  panels: { flex: 1, flexDirection: 'row', gap: spacing.lg, minHeight: 0 },
  panelContent: { gap: spacing.md, paddingBottom: spacing.md },
  side: { minHeight: 0, gap: spacing.md },
  sideActions: { gap: spacing.sm },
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
  stickyBar: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    padding: spacing.sm,
    backgroundColor: colours.card,
    borderTopWidth: 2,
    borderTopColor: colours.mint,
  },
  stickyLeft: {
    flex: 1,
    minWidth: 0,
    minHeight: MIN_TOUCH_TARGET,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  stickyButton: { flexShrink: 0 },
  stickyStacked: { flexDirection: 'column', alignItems: 'stretch' },
  stickyButtonFull: { alignSelf: 'stretch' },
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
  footerSummary: { flexDirection: 'row', justifyContent: 'space-between' },
  toast: {
    marginHorizontal: spacing.sm,
    marginTop: spacing.sm,
    paddingVertical: spacing.sm,
    paddingHorizontal: spacing.md,
    borderRadius: radii.sm,
    backgroundColor: colours.text,
  },
  toastText: { color: colours.card, fontFamily: fonts.bodyBold },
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
  muted: { color: colours.muted },
  bold: { fontFamily: fonts.bodyExtraBold },
  errorText: { color: colours.danger, fontFamily: fonts.bodyExtraBold },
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
  gap: { gap: spacing.xs },
  dropdown: {
    minHeight: 52,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    paddingHorizontal: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    backgroundColor: colours.card,
  },
  chipRow: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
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
  failBox: { gap: spacing.xs },
  reviewLine: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    paddingVertical: spacing.xs,
  },
  successIcon: {
    width: 56,
    height: 56,
    borderRadius: radii.pill,
    backgroundColor: colours.success,
    alignItems: 'center',
    justifyContent: 'center',
  },
  tokenNumber: {
    fontFamily: fonts.headingBold,
    fontSize: 56,
    lineHeight: 64,
    color: colours.primary,
  },
});
