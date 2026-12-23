import { Redirect, useLocalSearchParams, useRouter } from 'expo-router';
import React, { useCallback, useEffect, useState } from 'react';
import {
  ActivityIndicator,
  Pressable,
  ScrollView,
  StyleSheet,
  useWindowDimensions,
  View,
} from 'react-native';

import { refusalMessage } from '../../src/invoices/refusal';
import { useRequireProof } from '../../src/invoices/useRequireProof';
import { ApiError } from '../../src/api/client';

import type { Invoice } from '../../src/api/invoices';
import { useAuth } from '../../src/auth/AuthContext';
import { can } from '../../src/auth/permissions';
import { AddProofAction } from '../../src/invoices/AddProofAction';
import { useKitchenOn } from '../../src/invoices/useKitchenOn';
import { InvoiceOrderBlock } from '../../src/orders/InvoiceOrderBlock';
import { useInvoiceShare } from '../../src/invoices/InvoiceActions';
import { WaStatusLine } from '../../src/invoices/WaStatusLine';
import {
  InvoiceInfo,
  InvoiceItems,
  InvoicePayments,
  InvoiceStatusChip,
} from '../../src/invoices/InvoiceBody';
import { PaymentPicker } from '../../src/invoices/PaymentPicker';
import { newIdempotencyKey } from '../../src/invoices/draft';
import { formatPaise } from '../../src/invoices/money';
import {
  hasSplitErrors,
  paise,
  paymentBody,
  startSplit,
  validateSplit,
  type SplitErrors,
  type SplitPayment,
} from '../../src/invoices/splitPayment';
import { strings } from '../../src/strings';
import { colours, radii, spacing } from '../../src/theme/tokens';
import {
  Banner,
  Body,
  Button,
  Heading,
  Icon,
  NoAccess,
  Screen,
  Sheet,
  TextField,
} from '../../src/ui';
import {
  contentWidthFor,
  shellHasSideMenu,
  WORK_TWO_PANEL_MIN,
} from '../../src/orders/orderLayout';
import { AppShell } from '../../src/ui/AppShell';
import { MIN_TOUCH_TARGET, WORK_MAX_WIDTH } from '../../src/ui/constants';

const s = strings.invoice.manage;
const pay = strings.invoice.payment;
const LIST_PATH = '/invoices';

export default function InvoiceDetail() {
  const router = useRouter();
  const { id, from, returnTo } = useLocalSearchParams<{
    id: string;
    from?: string;
    returnTo?: string;
  }>();
  // Opened from an import's "View earlier invoice": going back returns to that review (its choices
  // were saved on the device), not to the invoice list.
  const backPath =
    from === 'import'
      ? `/import-invoice?returnTo=${returnTo === 'sales' ? 'sales' : 'home'}`
      : LIST_PATH;
  const { status, user, businesses, authedFetch } = useAuth();
  const business = businesses[0];
  const requireProof = useRequireProof();
  const permissions = business?.permissions ?? [];
  const isOwner = can(permissions, 'settings.manage');

  const [invoice, setInvoice] = useState<Invoice | null>(null);
  const [failed, setFailed] = useState(false);
  const kitchenOn = useKitchenOn();
  const [voidVisible, setVoidVisible] = useState(false);
  const [reason, setReason] = useState('');
  const [voiding, setVoiding] = useState(false);
  const [voidFailed, setVoidFailed] = useState(false);
  const [payVisible, setPayVisible] = useState(false);
  // "Mark as paid" uses the same payment card as Record payment: several payments, cash change, tip.
  const [markSplit, setMarkSplit] = useState<SplitPayment>(() => startSplit(0));
  const [payErrors, setPayErrors] = useState<SplitErrors>({ lines: {} });
  const [payFailed, setPayFailed] = useState<string | null>(null);
  const [paying, setPaying] = useState(false);
  const [unpaidVisible, setUnpaidVisible] = useState(false);
  // Step P2: Record payment on a bill that still has a balance due.
  const [recVisible, setRecVisible] = useState(false);
  const [recSplit, setRecSplit] = useState<SplitPayment>(() => startSplit(0));
  const [recErrors, setRecErrors] = useState<SplitErrors>({ lines: {} });
  const [recFailed, setRecFailed] = useState<string | null>(null);
  const [recSaving, setRecSaving] = useState(false);
  const [recKey, setRecKey] = useState(newIdempotencyKey);
  const [unpaying, setUnpaying] = useState(false);
  const [unpaidFailed, setUnpaidFailed] = useState(false);

  const load = useCallback(() => {
    if (!business || !id) return;
    setFailed(false);
    authedFetch<Invoice>(`/businesses/${business.id}/invoices/${id}/`)
      .then(setInvoice)
      .catch(() => setFailed(true));
  }, [authedFetch, business, id]);

  useEffect(() => {
    load();
  }, [load]);

  const share = useInvoiceShare(invoice);
  const [moreOpen, setMoreOpen] = useState(false);
  const { width } = useWindowDimensions();
  // Desktop (docs/design/LAYOUT.md): items left, the side panel right, decided from the width the
  // content really has (window minus the side menu), the same helper as the order screen.
  const contentWidth = contentWidthFor(width);
  const twoPanel = contentWidth >= WORK_TWO_PANEL_MIN;
  const sideWidth = contentWidth >= 960 ? 360 : 300;
  // From NAV_SIDE_BREAKPOINT up the side menu shows beside the screen (Sales is the nearest entry).
  const inShell = (screen: React.ReactElement) =>
    shellHasSideMenu(width) ? <AppShell active="sales">{screen}</AppShell> : screen;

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
  if (!can(permissions, 'sales.create') || !business) {
    return (
      <Screen>
        <NoAccess />
      </Screen>
    );
  }

  const businessId = business.id;

  async function confirmVoid() {
    if (!invoice || voiding) return;
    setVoiding(true);
    setVoidFailed(false);
    try {
      const voided = await authedFetch<Invoice>(
        `/businesses/${businessId}/invoices/${invoice.id}/void/`,
        { method: 'POST', body: reason.trim() ? { reason: reason.trim() } : {} },
      );
      setInvoice(voided);
      setVoidVisible(false);
      setReason('');
    } catch {
      setVoidFailed(true);
    } finally {
      setVoiding(false);
    }
  }

  async function confirmMarkPaid() {
    if (!invoice || paying) return;
    const found = validateSplit(
      totalPaise,
      markSplit,
      requireProof,
      splitWords((p) => pay.split.extraTitle(formatPaise(p))),
    );
    setPayErrors(found);
    setPayFailed(null);
    if (hasSplitErrors(found)) return;
    setPaying(true);
    try {
      const updated = await authedFetch<Invoice>(
        `/businesses/${businessId}/invoices/${invoice.id}/mark-paid/`,
        {
          method: 'POST',
          body: paymentBody(markSplit),
        },
      );
      // A 200 for an invoice that was already paid just returns its current state: show that.
      setInvoice(updated);
      setPayVisible(false);
    } catch (err) {
      if (err instanceof ApiError && err.status === 400 && err.fieldErrors?.proof_id) {
        setMarkSplit((current) => ({
          ...current,
          lines: current.lines.map((l) => ({ ...l, proofId: null })),
        }));
        setPayFailed(err.fieldErrors.proof_id);
      } else if (err instanceof ApiError && err.status === 409) {
        setPayFailed(pay.conflict);
      } else {
        // A 4xx refusal shows the server's reason; only network/5xx keep the generic line.
        setPayFailed(
          refusalMessage(err, strings.invoice.refusal.markPaidPrefix) ?? pay.markPaidFailed,
        );
      }
    } finally {
      setPaying(false);
    }
  }

  const balancePaise = paise(invoice?.balance_due ?? '0');
  const totalPaise = paise(invoice?.total ?? '0');

  const splitWords = (extraPaid: (p: number) => string) => ({
    modeRequired: pay.modeRequired,
    amountRequired: pay.split.errors.amountRequired,
    receivedLess: pay.split.errors.receivedLess,
    proofRequired: pay.proofRequired,
    payerTooLong: pay.split.errors.payerTooLong,
    stillToPay: (p: number) => pay.split.stillToPay(formatPaise(p)),
    extraPaid,
  });

  function openRecord() {
    setRecSplit(startSplit(balancePaise));
    setRecErrors({ lines: {} });
    setRecFailed(null);
    setRecKey(newIdempotencyKey());
    setRecVisible(true);
  }

  async function saveRecord() {
    if (!invoice || recSaving) return;
    const found = validateSplit(
      balancePaise,
      recSplit,
      requireProof,
      splitWords(() => pay.split.recordTooMuch(formatPaise(balancePaise))),
      true,
    );
    setRecErrors(found);
    setRecFailed(null);
    if (hasSplitErrors(found)) return;
    setRecSaving(true);
    try {
      const line = paymentBody(recSplit).lines[0];
      const updated = await authedFetch<Invoice>(
        `/businesses/${businessId}/invoices/${invoice.id}/payments/`,
        { method: 'POST', body: { ...line, idempotency_key: recKey } },
      );
      setInvoice(updated);
      setRecVisible(false);
      setRecKey(newIdempotencyKey());
    } catch (err) {
      if (err instanceof ApiError && err.status === 400 && err.fieldErrors?.proof_id) {
        setRecSplit((current) => ({
          ...current,
          lines: current.lines.map((l) => ({ ...l, proofId: null })),
        }));
        setRecFailed(err.fieldErrors.proof_id);
      } else {
        setRecFailed(refusalMessage(err, pay.split.recordFailed) ?? pay.split.recordFailed);
      }
    } finally {
      setRecSaving(false);
    }
  }

  async function confirmMarkUnpaid() {
    if (!invoice || unpaying) return;
    setUnpaying(true);
    setUnpaidFailed(false);
    try {
      const updated = await authedFetch<Invoice>(
        `/businesses/${businessId}/invoices/${invoice.id}/mark-unpaid/`,
        { method: 'POST', body: {} },
      );
      setInvoice(updated);
      setUnpaidVisible(false);
    } catch {
      setUnpaidFailed(true);
    } finally {
      setUnpaying(false);
    }
  }

  const voided = invoice?.status === 'void';

  // The actions, primary first: Record payment while money is owed, otherwise Send on WhatsApp.
  type ActionItem = { key: string; label: string; onPress: () => void; disabled?: boolean };
  const actions: ActionItem[] = [];
  if (invoice && !voided) {
    const canShare = invoice.source !== 'imported';
    // Guest tabs: a bill that sits on a tab is paid from the tab, never on its own.
    const onTab = Boolean(invoice.tab_info) && invoice.payment_status !== 'paid';
    if (onTab) {
      actions.push({
        key: 'partOfTab',
        label: strings.tabs.partOfTab,
        onPress: () => router.push(`/tabs/${invoice.tab_info?.id}` as never),
      });
    } else if (invoice.payment_status !== 'paid') {
      actions.push({ key: 'record', label: pay.split.recordPayment, onPress: openRecord });
    }
    if (canShare) {
      actions.push({
        key: 'send',
        label: s.sendWhatsApp,
        onPress: share.onSend,
        disabled: share.busy,
      });
      actions.push({ key: 'print', label: s.print, onPress: share.onPrint, disabled: share.busy });
    }
    if (onTab) {
      // Nothing else to do with the payment here: the tab takes it.
    } else if (invoice.payment_status === 'unpaid') {
      actions.push({
        key: 'markPaid',
        label: pay.markPaid,
        onPress: () => {
          setMarkSplit(startSplit(totalPaise));
          setPayErrors({ lines: {} });
          setPayFailed(null);
          setPayVisible(true);
        },
      });
    } else if (isOwner) {
      actions.push({
        key: 'markUnpaid',
        label: pay.markUnpaid,
        onPress: () => {
          setUnpaidFailed(false);
          setUnpaidVisible(true);
        },
      });
    }
    if (
      isOwner ||
      (invoice.payment_status === 'on_tab' && can(business?.permissions ?? [], 'tabs.manage'))
    ) {
      actions.push({
        key: 'void',
        label: s.voidButton,
        onPress: () => {
          setVoidFailed(false);
          setVoidVisible(true);
        },
      });
    }
  }
  const [primary, ...others] = actions;
  const needsProof =
    invoice !== null &&
    !voided &&
    invoice.payment_status === 'paid' &&
    invoice.payment_mode !== 'cash' &&
    !invoice.proof_available &&
    !invoice.proof_removed &&
    Boolean(business);

  const header = (
    <View style={styles.header}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel="Go back"
        onPress={() => router.replace(backPath)}
        style={styles.backBtn}
      >
        <Icon name="back" size={22} colour={colours.text} />
      </Pressable>
      <View style={styles.flex}>
        <Heading level={2}>{s.detailTitle}</Heading>
      </View>
      {invoice ? <InvoiceStatusChip invoice={invoice} /> : null}
    </View>
  );

  const notices = (
    <>
      {failed ? (
        <View style={styles.stack}>
          <Banner kind="error">{s.detailFailed}</Banner>
          <Button label={s.tryAgain} variant="secondary" onPress={load} />
        </View>
      ) : null}
      {!invoice && !failed ? <ActivityIndicator color={colours.primary} /> : null}
      {voided ? <Banner kind="warning">{s.voidedBanner}</Banner> : null}
    </>
  );

  const orderBlock =
    invoice && kitchenOn && invoice.order_id ? (
      <InvoiceOrderBlock
        invoice={invoice}
        canManageTokens={business?.role === 'owner' || business?.role === 'manager'}
        onChanged={load}
      />
    ) : null;

  // Left on desktop: what was sold. On a phone it follows the info and payments.
  const itemsPanel = invoice ? <InvoiceItems invoice={invoice} /> : null;
  // Right on desktop: who and when, what was paid, the proof. On a phone it comes first.
  const sidePanel = invoice ? (
    <>
      <InvoiceInfo invoice={invoice} />
      <InvoicePayments invoice={invoice} />
      <WaStatusLine invoice={invoice} />
      {needsProof && business ? (
        <AddProofAction businessId={business.id} invoice={invoice} onAttached={setInvoice} />
      ) : null}
      {orderBlock}
      {voided ? <Body style={styles.muted}>{s.voidedNote}</Body> : null}
      {share.error ? <Banner kind="error">{share.error}</Banner> : null}
    </>
  ) : null;

  const sheets = (
    <>
      {share.phoneSheet}
      <Sheet visible={moreOpen} onClose={() => setMoreOpen(false)} title={s.moreActions}>
        <View style={styles.stack}>
          {others.map((action) => (
            <Button
              key={action.key}
              label={action.label}
              variant="secondary"
              disabled={action.disabled}
              onPress={() => {
                setMoreOpen(false);
                action.onPress();
              }}
            />
          ))}
        </View>
      </Sheet>

      <Sheet visible={payVisible} onClose={() => setPayVisible(false)} title={pay.markPaidTitle}>
        <View style={styles.stack}>
          {payFailed ? <Banner kind="error">{payFailed}</Banner> : null}
          <PaymentPicker
            allowUnpaid={false}
            value={{ paid: true, mode: '', proofId: null }}
            onChange={() => {}}
            proofRequired={requireProof}
            split={{
              totalPaise,
              value: markSplit,
              errors: payErrors,
              onChange: (next) => {
                setMarkSplit(next);
                setPayErrors({ lines: {} });
              },
            }}
          />
          <Button
            label={pay.markPaidConfirm}
            variant="primary"
            onPress={confirmMarkPaid}
            loading={paying}
          />
          <Button
            label={strings.invoice.manage.voidSheet.keep}
            variant="secondary"
            onPress={() => setPayVisible(false)}
            disabled={paying}
          />
        </View>
      </Sheet>

      <Sheet
        visible={recVisible}
        onClose={() => setRecVisible(false)}
        title={pay.split.recordTitle}
      >
        <View style={styles.stack}>
          <Body>
            {pay.split.balanceRow}: {formatPaise(balancePaise)}
          </Body>
          {recFailed ? <Banner kind="error">{recFailed}</Banner> : null}
          <PaymentPicker
            allowUnpaid={false}
            value={{ paid: true, mode: '', proofId: null }}
            onChange={() => {}}
            proofRequired={requireProof}
            split={{
              totalPaise: balancePaise,
              value: recSplit,
              errors: recErrors,
              onChange: (next) => {
                setRecSplit(next);
                setRecErrors({ lines: {} });
              },
              allowBalance: true,
              recordOnly: true,
            }}
          />
          <Button
            label={pay.split.recordSave}
            variant="primary"
            onPress={saveRecord}
            loading={recSaving}
          />
          <Button
            label={strings.invoice.manage.voidSheet.keep}
            variant="secondary"
            onPress={() => setRecVisible(false)}
            disabled={recSaving}
          />
        </View>
      </Sheet>

      <Sheet
        visible={unpaidVisible}
        onClose={() => setUnpaidVisible(false)}
        title={pay.unpaidTitle}
      >
        <View style={styles.stack}>
          <Body>{pay.unpaidBody}</Body>
          {unpaidFailed ? <Banner kind="error">{pay.unpaidFailed}</Banner> : null}
          <Button
            label={pay.unpaidConfirm}
            variant="primary"
            onPress={confirmMarkUnpaid}
            loading={unpaying}
          />
          <Button
            label={pay.unpaidKeep}
            variant="secondary"
            onPress={() => setUnpaidVisible(false)}
            disabled={unpaying}
          />
        </View>
      </Sheet>

      <Sheet visible={voidVisible} onClose={() => setVoidVisible(false)} title={s.voidSheet.title}>
        <View style={styles.stack}>
          <Body>{s.voidSheet.body}</Body>
          {kitchenOn && invoice?.order_id ? (
            <Body style={styles.muted}>{strings.orderBits.voidTokensNote}</Body>
          ) : null}
          {voidFailed ? <Banner kind="error">{s.voidSheet.failed}</Banner> : null}
          <TextField
            label={s.voidSheet.reason}
            value={reason}
            onChangeText={setReason}
            maxLength={200}
          />
          <Button
            label={s.voidSheet.confirm}
            variant="primary"
            onPress={confirmVoid}
            loading={voiding}
          />
          <Button
            label={s.voidSheet.keep}
            variant="secondary"
            onPress={() => setVoidVisible(false)}
            disabled={voiding}
          />
        </View>
      </Sheet>
    </>
  );

  if (twoPanel) {
    // Desktop: the page does not scroll. Items scroll in their own panel; the side panel keeps its
    // actions pinned at the bottom.
    return inShell(
      <Screen fit maxWidth={WORK_MAX_WIDTH}>
        {header}
        {notices}
        {invoice ? (
          <View style={styles.panels}>
            <ScrollView style={styles.main} contentContainerStyle={styles.panelContent}>
              {itemsPanel}
            </ScrollView>
            <View style={[styles.side, { width: sideWidth }]}>
              <ScrollView style={styles.main} contentContainerStyle={styles.panelContent}>
                {sidePanel}
              </ScrollView>
              {primary ? (
                <View style={styles.sideActions}>
                  <Button
                    label={primary.label}
                    variant="primary"
                    onPress={primary.onPress}
                    disabled={primary.disabled}
                  />
                  {others.length > 0 ? (
                    <View style={styles.actionGrid}>
                      {others.map((action) => (
                        <View key={action.key} style={styles.actionCell}>
                          <Button
                            label={action.label}
                            variant="secondary"
                            onPress={action.onPress}
                            disabled={action.disabled}
                          />
                        </View>
                      ))}
                    </View>
                  ) : null}
                </View>
              ) : null}
            </View>
          </View>
        ) : null}
        {sheets}
      </Screen>,
    );
  }

  // Phone and tablet: one column; the primary action sticks to the bottom, the rest sit under More.
  return inShell(
    <Screen
      bottomBar={
        primary ? (
          <View style={styles.bar}>
            <View style={styles.flex}>
              <Button
                label={primary.label}
                variant="primary"
                onPress={primary.onPress}
                disabled={primary.disabled}
              />
            </View>
            {others.length > 0 ? (
              <Button label={s.moreActions} variant="secondary" onPress={() => setMoreOpen(true)} />
            ) : null}
          </View>
        ) : undefined
      }
    >
      <View style={styles.page}>
        {header}
        {notices}
        {sidePanel}
        {itemsPanel}
      </View>
      {sheets}
    </Screen>,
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
  stack: { gap: spacing.sm },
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
  // Desktop two-panel layout.
  panels: { flex: 1, flexDirection: 'row', gap: spacing.lg, minHeight: 0 },
  main: { flex: 1, minWidth: 0 },
  panelContent: { gap: spacing.md, paddingBottom: spacing.md },
  side: { minHeight: 0, gap: spacing.md },
  sideActions: {
    gap: spacing.sm,
    paddingTop: spacing.md,
    borderTopWidth: 2,
    borderTopColor: colours.mint,
  },
  actionGrid: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  actionCell: { flexGrow: 1, flexBasis: '45%' },
  // Phone sticky bar.
  bar: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    padding: spacing.md,
    backgroundColor: colours.card,
    borderTopWidth: 2,
    borderTopColor: colours.mint,
  },
});
