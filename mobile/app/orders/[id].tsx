import { Redirect, useFocusEffect, useLocalSearchParams, useRouter } from 'expo-router';
import React, { useCallback, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, useWindowDimensions, View } from 'react-native';

import type { OpenOrderDetail, OrderLine, OrderToken } from '../../src/api/orders';
import { useAuth } from '../../src/auth/AuthContext';
import { can } from '../../src/auth/permissions';
import { formatDateTime, formatRupees, formatSoldQty } from '../../src/format';
import { refusalMessage } from '../../src/invoices/refusal';
import { CancelSheet, type CancelChoice } from '../../src/orders/CancelSheet';
import { contentWidthFor, WORK_TWO_PANEL_MIN } from '../../src/orders/orderLayout';
import { usePrintRunningBill } from '../../src/orders/usePrintRunningBill';
import { strings } from '../../src/strings';
import { colours, fonts, radii, spacing } from '../../src/theme/tokens';
import {
  AppShell,
  Banner,
  Body,
  Button,
  Card,
  Heading,
  NoAccess,
  ReadError,
  Screen,
  SkeletonList,
  Small,
} from '../../src/ui';
import { HOME_CONTENT_WIDTH, WORK_MAX_WIDTH } from '../../src/ui/constants';

const s = strings.openOrder;

function tokenState(token: OrderToken): keyof typeof s.tokenStates {
  if (token.status === 'cancelled') return 'cancelled';
  if (token.status === 'open') return 'preparing';
  return token.delivered ? 'delivered' : 'ready';
}

export default function OrderScreen() {
  const router = useRouter();
  const { width: windowWidth } = useWindowDimensions();
  const params = useLocalSearchParams<{ id: string }>();
  const orderId = Number(params.id);
  const { status, user, businesses, authedFetch } = useAuth();
  const business = businesses[0];
  const permissions = business?.permissions ?? [];
  const canOpen = can(permissions, 'orders.open');
  const canCancel = can(permissions, 'orders.cancel');
  const canSettle = can(permissions, 'orders.settle');
  const timezone = business?.timezone ?? 'Asia/Kolkata';

  const [order, setOrder] = useState<OpenOrderDetail | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [cancelLine, setCancelLine] = useState<OrderLine | null>(null);
  const [cancelAll, setCancelAll] = useState(false);
  const [printError, setPrintError] = useState<string | null>(null);
  const printBill = usePrintRunningBill();

  const load = useCallback(() => {
    if (!business || !Number.isFinite(orderId)) return;
    setFailed(false);
    authedFetch<OpenOrderDetail>(`/businesses/${business.id}/orders/${orderId}/`)
      .then(setOrder)
      .catch(() => setFailed(true))
      .finally(() => setLoading(false));
  }, [authedFetch, business, orderId]);

  // Reload whenever the screen is shown again (after adding items or billing).
  useFocusEffect(
    useCallback(() => {
      load();
    }, [load]),
  );

  // Wait for the saved session to come back before deciding: a reload or a deep link to an order
  // must open that order, not bounce through the login page to Home.
  if (status === 'bootstrapping') {
    return (
      <View style={styles.loading}>
        <ActivityIndicator color={colours.primary} />
      </View>
    );
  }
  if (status === 'signedOut' || !user) return <Redirect href="/login" />;
  if (!business) return null;

  const wide = contentWidthFor(windowWidth) >= WORK_TWO_PANEL_MIN;
  const back = () => (router.canGoBack() ? router.back() : router.replace('/sales'));

  async function post(path: string, body: object): Promise<string | null> {
    try {
      await authedFetch(`/businesses/${business!.id}/orders/${orderId}/${path}`, {
        method: 'POST',
        body,
      });
      load();
      return null;
    } catch (err) {
      return refusalMessage(err, '') ?? s.actionFailed;
    }
  }

  /** Prints the running bill (what is ordered so far) and leaves the order open. */
  async function printRunningBill() {
    if (!order) return;
    setPrintError(await printBill(order.id, order));
  }

  async function confirmCancelItem(choice: CancelChoice) {
    const result = await post(`items/${cancelLine!.id}/cancel/`, {
      reason: choice.reason,
      note: choice.note,
      ...(choice.quantity !== null ? { quantity: String(choice.quantity) } : {}),
    });
    if (result === null) setCancelLine(null);
    return result;
  }

  async function confirmCancelOrder(choice: CancelChoice) {
    const result = await post('cancel/', { reason: choice.reason, note: choice.note });
    if (result === null) setCancelAll(false);
    return result;
  }

  const isOpen = order?.status === 'open';
  const active = (order?.items ?? []).filter((item) => item.status === 'active');
  const cancelled = (order?.items ?? []).filter((item) => item.status === 'cancelled');
  const tokens = (order?.tokens ?? []).filter((t) => t.status !== 'cancelled' || cancelled.length);

  const summary = order ? (
    <Card style={styles.summary}>
      <View style={styles.summaryTop}>
        <Heading level={2}>{order.label || strings.order.defaultLabel}</Heading>
        <View style={[styles.chip, order.status === 'cancelled' ? styles.chipOff : null]}>
          <Small style={styles.chipText}>{s.status[order.status]}</Small>
        </View>
      </View>
      <Small style={styles.muted}>{s.openedAt(formatDateTime(order.opened_at, timezone))}</Small>
      <Small style={styles.muted}>{s.total}</Small>
      <Heading level={1}>{formatRupees(order.running_total)}</Heading>
      {order.status === 'closed' && order.invoice_id ? (
        <>
          <Body>{s.billedNote(order.invoice_number ?? '')}</Body>
          <Button
            label={s.viewInvoice}
            variant="primary"
            onPress={() => router.push(`/invoices/${order.invoice_id}`)}
          />
        </>
      ) : null}
      {order.status === 'cancelled' ? <Banner kind="info">{s.cancelledNote}</Banner> : null}
      {isOpen ? (
        <View style={styles.actions}>
          {canOpen ? (
            <Button
              label={s.addItems}
              variant="secondary"
              onPress={() => router.push(`/orders/new?orderId=${order.id}`)}
            />
          ) : null}
          <Button label={s.printBill} variant="outline" onPress={printRunningBill} />
          {printError ? <Banner kind="error">{printError}</Banner> : null}
          {canSettle ? (
            <Button
              label={s.billAndPay}
              variant="primary"
              disabled={active.length === 0}
              onPress={() => router.push(`/orders/new?orderId=${order.id}&settle=1`)}
            />
          ) : null}
          {canCancel ? (
            <Button label={s.cancelOrder} variant="danger" onPress={() => setCancelAll(true)} />
          ) : null}
          {!canSettle && !canCancel ? <Small style={styles.muted}>{s.notYours}</Small> : null}
        </View>
      ) : null}
    </Card>
  ) : null;

  const itemsPanel = order ? (
    <View style={styles.items}>
      {tokens.map((token) => {
        const lines = active.filter((item) => item.token_id === token.id);
        if (lines.length === 0) return null;
        return (
          <View key={token.id} style={styles.tokenBlock}>
            <View style={styles.tokenHead}>
              <Body style={styles.bold}>{token.display}</Body>
              {token.is_addon ? <Small style={styles.addon}>{s.tokenAddon}</Small> : null}
              <Small style={styles.muted}>{s.tokenStates[tokenState(token)]}</Small>
            </View>
            {lines.map((line) => (
              <View key={line.id} style={styles.lineBlock}>
                <View style={styles.line}>
                  <Body style={styles.lineMain}>
                    {formatSoldQty(line.quantity)} × {line.name}
                  </Body>
                  <Body style={styles.bold}>{formatRupees(line.amount)}</Body>
                </View>
                {line.note || (isOpen && canCancel) ? (
                  <View style={styles.line}>
                    <Small style={[styles.muted, styles.lineMain]}>{line.note}</Small>
                    {isOpen && canCancel ? (
                      <Pressable
                        accessibilityRole="button"
                        accessibilityLabel={`${s.reduceItem} ${line.name}`}
                        onPress={() => setCancelLine(line)}
                        style={styles.lineAction}
                      >
                        <Small style={styles.linkDanger}>{s.reduceItem}</Small>
                      </Pressable>
                    ) : null}
                  </View>
                ) : null}
              </View>
            ))}
          </View>
        );
      })}
      {active.length === 0 ? <Body style={styles.muted}>{s.noItemsLeft}</Body> : null}
      {cancelled.length > 0 ? (
        <View style={styles.tokenBlock}>
          <Body style={styles.bold}>{s.cancelledSection}</Body>
          {cancelled.map((line) => (
            <View key={line.id} style={styles.line}>
              <View style={styles.lineMain}>
                <Body style={styles.struck}>
                  {s.cancelledLine(formatSoldQty(line.quantity), line.name)}
                  {line.token_display ? ` (${line.token_display})` : ''}
                </Body>
                <Small style={styles.muted}>
                  {s.cancelledBy(
                    line.cancel_reason,
                    `${line.cancelled_by_name ?? ''}${
                      line.cancelled_at ? ` · ${formatDateTime(line.cancelled_at, timezone)}` : ''
                    }`,
                  )}
                </Small>
              </View>
            </View>
          ))}
        </View>
      ) : null}
    </View>
  ) : null;

  const body = failed ? (
    <ReadError onRetry={load} loading={loading} />
  ) : loading || !order ? (
    <SkeletonList count={3} height={72} />
  ) : wide ? (
    <View style={styles.cols}>
      <View style={styles.main}>{itemsPanel}</View>
      <View style={styles.side}>{summary}</View>
    </View>
  ) : (
    <>
      {summary}
      {itemsPanel}
    </>
  );

  if (!canOpen && !can(permissions, 'sales.view') && !can(permissions, 'floor.view')) {
    return (
      <AppShell active="sales">
        <Screen maxWidth={HOME_CONTENT_WIDTH}>
          <NoAccess />
        </Screen>
      </AppShell>
    );
  }

  return (
    <AppShell active="sales">
      <Screen maxWidth={wide ? WORK_MAX_WIDTH : HOME_CONTENT_WIDTH}>
        <View style={styles.header}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Go back"
            onPress={back}
            style={styles.backBtn}
          >
            <Small style={styles.link}>‹ {strings.sales.title}</Small>
          </Pressable>
        </View>
        {loading && !order ? <ActivityIndicator color={colours.primary} /> : null}
        {body}
      </Screen>

      <CancelSheet
        visible={cancelLine !== null}
        title={cancelLine ? s.cancelItemTitle(cancelLine.name) : ''}
        maxQuantity={cancelLine ? Number(cancelLine.quantity) : null}
        confirmLabel={s.cancelItemConfirm}
        onClose={() => setCancelLine(null)}
        onConfirm={confirmCancelItem}
      />
      <CancelSheet
        visible={cancelAll}
        title={s.cancelOrderTitle}
        body={s.cancelOrderBody}
        confirmLabel={s.cancelOrderConfirm}
        onClose={() => setCancelAll(false)}
        onConfirm={confirmCancelOrder}
      />
    </AppShell>
  );
}

const styles = StyleSheet.create({
  header: { flexDirection: 'row', alignItems: 'center' },
  backBtn: { minHeight: 44, justifyContent: 'center' },
  link: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  linkDanger: { color: colours.danger, fontFamily: fonts.bodyExtraBold },
  loading: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colours.background,
  },
  muted: { color: colours.muted },
  bold: { fontFamily: fonts.bodyExtraBold },
  cols: { flexDirection: 'row', alignItems: 'flex-start', gap: spacing.xl },
  main: { flex: 1, minWidth: 0 },
  side: { width: 360 },
  summary: { gap: spacing.xs },
  summaryTop: { flexDirection: 'row', alignItems: 'center', justifyContent: 'space-between' },
  chip: {
    paddingHorizontal: spacing.md,
    paddingVertical: 4,
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
  },
  chipOff: { backgroundColor: colours.background },
  chipText: { fontFamily: fonts.bodyExtraBold },
  actions: { gap: spacing.sm, marginTop: spacing.sm },
  items: { gap: spacing.md },
  tokenBlock: {
    gap: spacing.xs,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    padding: spacing.md,
  },
  tokenHead: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, flexWrap: 'wrap' },
  addon: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  lineBlock: { gap: 0 },
  line: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, minHeight: 32 },
  lineMain: { flex: 1, minWidth: 0 },
  lineAction: { minHeight: 44, justifyContent: 'center' },
  struck: { textDecorationLine: 'line-through', color: colours.muted },
});
