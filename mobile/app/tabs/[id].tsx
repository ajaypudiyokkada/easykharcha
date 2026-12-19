import { Redirect, useLocalSearchParams, useRouter } from 'expo-router';
import React, { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, Linking, Pressable, StyleSheet, View } from 'react-native';

import type { TabDetail } from '../../src/api/tabs';
import { useAuth } from '../../src/auth/AuthContext';
import { can } from '../../src/auth/permissions';
import { PaymentBadge } from '../../src/tabs/PaymentBadge';
import { ProofThumb } from '../../src/tabs/ProofThumb';
import { formatDate, formatRupees } from '../../src/format';
import { printReceipt } from '../../src/invoices/print';
import { strings } from '../../src/strings';
import { buildReceiptLines, buildStatementLines } from '../../src/tabs/statement';
import { TabPaymentSheet } from '../../src/tabs/TabPaymentSheet';
import { useGuestTabs } from '../../src/tabs/useGuestTabsOn';
import { colours, fonts, radii, spacing } from '../../src/theme/tokens';
import {
  AppShell,
  Banner,
  Body,
  Button,
  Heading,
  Icon,
  NoAccess,
  ReadError,
  Screen,
  Sheet,
  Small,
} from '../../src/ui';
import { HOME_CONTENT_WIDTH, MIN_TOUCH_TARGET } from '../../src/ui/constants';
import { contentWidthFor, WORK_TWO_PANEL_MIN } from '../../src/orders/orderLayout';
import { useWindowDimensions } from 'react-native';

const s = strings.tabs;

/** One guest's tab: every bill, the totals, the payment history, and the two ways to pay. */
export default function TabScreen() {
  const router = useRouter();
  const { id } = useLocalSearchParams<{ id?: string }>();
  const { status, user, businesses, authedFetch } = useAuth();
  const { width } = useWindowDimensions();
  const business = businesses[0];
  const allowed = Boolean(business && can(business.permissions ?? [], 'sales.create'));
  const canSeeProof = Boolean(business && can(business.permissions ?? [], 'tabs.manage'));
  const { on: tabsOn, loaded: tabsLoaded } = useGuestTabs(allowed);
  const [tab, setTab] = useState<TabDetail | null>(null);
  const [failed, setFailed] = useState(false);
  const [paying, setPaying] = useState<'full' | 'part' | null>(null);
  const [receipt, setReceipt] = useState<{ amount: string; mode: string } | null>(null);
  const [shareError, setShareError] = useState<string | null>(null);

  const load = useCallback(() => {
    if (!business || !id) return;
    setFailed(false);
    authedFetch<TabDetail>(`/businesses/${business.id}/tabs/${id}/`)
      .then(setTab)
      .catch(() => setFailed(true));
  }, [authedFetch, business, id]);
  useEffect(() => {
    if (allowed && tabsOn) load();
  }, [allowed, tabsOn, load]);

  if (status === 'bootstrapping') {
    return (
      <View style={styles.loading}>
        <ActivityIndicator color={colours.primary} />
      </View>
    );
  }
  if (status === 'signedOut' || !user) return <Redirect href="/login" />;
  if (!business || !allowed) {
    return (
      <AppShell active="sales">
        <Screen maxWidth={HOME_CONTENT_WIDTH}>
          <NoAccess />
        </Screen>
      </AppShell>
    );
  }
  if (tabsLoaded && !tabsOn) return <Redirect href="/sales" />;

  const wide = contentWidthFor(width) >= WORK_TWO_PANEL_MIN;
  const open = tab?.status === 'open';

  function statementText(detail: TabDetail): string {
    return buildStatementLines(business.name, detail).join('\n');
  }
  async function shareStatement(detail: TabDetail) {
    setShareError(null);
    const phone = detail.guest.mobile.replace(/\D/g, '').slice(-10);
    const text = encodeURIComponent(statementText(detail));
    const url =
      phone.length === 10 ? `https://wa.me/91${phone}?text=${text}` : `https://wa.me/?text=${text}`;
    Linking.openURL(url).catch(() => setShareError(s.shareFailed));
  }
  function printStatement(detail: TabDetail) {
    setShareError(null);
    if (!printReceipt(buildStatementLines(business.name, detail), '80')) {
      setShareError(s.printUnavailable);
    }
  }

  const actions = tab ? (
    <View style={styles.actions}>
      {open ? (
        <>
          <Button
            label={s.settleFull(formatRupees(tab.balance))}
            onPress={() => setPaying('full')}
          />
          <Button label={s.payPart} variant="outline" onPress={() => setPaying('part')} />
        </>
      ) : (
        <Banner kind="info">{s.closed}</Banner>
      )}
      <Button label={s.shareStatement} variant="outline" onPress={() => shareStatement(tab)} />
      <Button label={s.printStatement} variant="outline" onPress={() => printStatement(tab)} />
      {shareError ? <Banner kind="error">{shareError}</Banner> : null}
    </View>
  ) : null;

  const totals = tab ? (
    <View style={styles.card}>
      <View style={styles.totalRow}>
        <Body>{s.billed}</Body>
        <Body style={styles.bold}>{formatRupees(tab.billed)}</Body>
      </View>
      <View style={styles.totalRow}>
        <Body>{s.paid}</Body>
        <Body style={styles.bold}>{formatRupees(tab.paid)}</Body>
      </View>
      <View style={styles.totalRow}>
        <Body style={styles.bold}>{s.balance}</Body>
        <Body style={styles.bold}>{formatRupees(tab.balance)}</Body>
      </View>
    </View>
  ) : null;

  const bills = tab ? (
    <View style={styles.card}>
      <Heading level={3}>{s.bills}</Heading>
      {tab.invoices.map((inv) => (
        <Pressable
          key={inv.id}
          accessibilityRole="button"
          accessibilityLabel={`${inv.number}, ${formatRupees(inv.total)}`}
          onPress={() => router.push(`/invoices/${inv.id}` as never)}
          style={styles.billRow}
        >
          <View style={styles.billText}>
            <Body style={styles.bold}>{inv.number}</Body>
            <Small style={styles.muted}>{formatDate(inv.sale_date, business.timezone)}</Small>
          </View>
          <PaymentBadge status={inv.payment_status} balance={inv.balance} />
          <Body style={styles.bold}>{formatRupees(inv.total)}</Body>
        </Pressable>
      ))}
    </View>
  ) : null;

  const history = tab ? (
    <View style={styles.card}>
      <Heading level={3}>{s.payments}</Heading>
      {tab.payments.length === 0 ? <Small style={styles.muted}>{s.noPayments}</Small> : null}
      {tab.payments.map((p) => (
        <View key={p.id} style={styles.totalRow}>
          {canSeeProof && p.mode !== 'cash' && p.proof_available ? (
            <ProofThumb tabId={tab.id} paymentId={p.id} />
          ) : null}
          <Small style={[styles.muted, styles.flex]}>
            {[
              formatDate(p.created_at, business.timezone),
              strings.invoice.payment.modes[p.mode as keyof typeof strings.invoice.payment.modes] ??
                p.mode,
              p.reference,
            ]
              .filter(Boolean)
              .join(' · ')}
          </Small>
          <Body style={styles.bold}>{formatRupees(p.amount)}</Body>
        </View>
      ))}
    </View>
  ) : null;

  return (
    <AppShell active="sales">
      <Screen maxWidth={HOME_CONTENT_WIDTH}>
        <View style={styles.header}>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel="Go back"
            onPress={() => router.replace('/tabs' as never)}
            style={styles.backBtn}
          >
            <Icon name="back" size={22} colour={colours.text} />
          </Pressable>
          <View style={styles.headerText}>
            <Heading level={2}>{tab ? tab.guest.name : s.openTabs}</Heading>
            {tab ? (
              <Small style={styles.muted}>
                {[tab.number, tab.guest.room_ref, tab.guest.mobile].filter(Boolean).join(' · ')}
              </Small>
            ) : null}
          </View>
        </View>
        {failed ? (
          <ReadError onRetry={load} loading={false} />
        ) : !tab ? (
          <ActivityIndicator color={colours.primary} />
        ) : wide ? (
          <View style={styles.twoPanel}>
            <View style={styles.main}>
              {bills}
              {history}
            </View>
            <View style={styles.side}>
              {totals}
              {actions}
            </View>
          </View>
        ) : (
          <View style={styles.stack}>
            {totals}
            {actions}
            {bills}
            {history}
          </View>
        )}
      </Screen>

      {tab && paying ? (
        <TabPaymentSheet
          tab={tab}
          full={paying === 'full'}
          onClose={() => setPaying(null)}
          onPaid={(updated, amount, mode) => {
            setTab(updated);
            setPaying(null);
            setReceipt({ amount, mode });
          }}
        />
      ) : null}
      {tab && receipt ? (
        <Sheet visible onClose={() => setReceipt(null)} title={s.paidTitle}>
          <View style={styles.stack}>
            <Body>
              {formatRupees(receipt.amount)} · {s.balance} {formatRupees(tab.balance)}
            </Body>
            <Button
              label={s.receiptWhatsapp}
              onPress={() => {
                const phone = tab.guest.mobile.replace(/\D/g, '').slice(-10);
                const text = encodeURIComponent(
                  buildReceiptLines(business.name, tab, receipt.amount, receipt.mode).join('\n'),
                );
                Linking.openURL(
                  phone.length === 10
                    ? `https://wa.me/91${phone}?text=${text}`
                    : `https://wa.me/?text=${text}`,
                ).catch(() => undefined);
              }}
            />
            <Button
              label={s.receiptPrint}
              variant="outline"
              onPress={() =>
                printReceipt(
                  buildReceiptLines(business.name, tab, receipt.amount, receipt.mode),
                  '80',
                )
              }
            />
            <Button label={s.done} variant="secondary" onPress={() => setReceipt(null)} />
          </View>
        </Sheet>
      ) : null}
    </AppShell>
  );
}

const styles = StyleSheet.create({
  loading: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colours.background,
  },
  header: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm },
  headerText: { flex: 1, minWidth: 0 },
  backBtn: {
    width: MIN_TOUCH_TARGET,
    height: MIN_TOUCH_TARGET,
    alignItems: 'center',
    justifyContent: 'center',
  },
  stack: { gap: spacing.md },
  twoPanel: { flexDirection: 'row', gap: spacing.lg, alignItems: 'flex-start' },
  main: { flex: 1, minWidth: 0, gap: spacing.md },
  side: { width: 340, gap: spacing.md },
  actions: { gap: spacing.sm },
  card: {
    gap: spacing.sm,
    padding: spacing.lg,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.lg,
    backgroundColor: colours.card,
  },
  totalRow: {
    flexDirection: 'row',
    justifyContent: 'space-between',
    alignItems: 'center',
    gap: spacing.md,
  },
  billRow: {
    minHeight: MIN_TOUCH_TARGET,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
  },
  billText: { flex: 1, minWidth: 0 },
  badge: {
    paddingHorizontal: spacing.sm,
    paddingVertical: 2,
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
  },
  badgeText: { color: colours.text, fontFamily: fonts.bodyExtraBold },
  flex: { flex: 1, minWidth: 0 },
  bold: { fontFamily: fonts.bodyExtraBold },
  muted: { color: colours.muted },
});
