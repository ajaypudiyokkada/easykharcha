import { useRouter } from 'expo-router';
import React, { useEffect, useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import type { Invoice } from '../api/invoices';
import type { TabList } from '../api/tabs';
import { useAuth } from '../auth/AuthContext';
import { formatRupees } from '../format';
import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Banner, Body, Icon, Small, TextField } from '../ui';
import { MIN_TOUCH_TARGET } from '../ui/constants';
import { PaymentBadge } from './PaymentBadge';
import { ChoiceChips } from './Chips';
import { useGuestTabsOn } from './useGuestTabsOn';

const s = strings.tabs;
type Filter = 'all' | 'paid' | 'on_tab' | 'today';

/** Top of Sales: a visible bill search (invoice no, name, mobile, room) with All / Paid / On tab /
 * Today chips, and — when Guest tabs is on — the Open tabs card. */
export function SalesTop({ timezone }: { timezone: string }) {
  const router = useRouter();
  const { authedFetch, businesses } = useAuth();
  const businessId = businesses[0]?.id;
  const tabsOn = useGuestTabsOn();
  const [query, setQuery] = useState('');
  const [filter, setFilter] = useState<Filter>('all');
  const [results, setResults] = useState<Invoice[] | null>(null);
  const [failed, setFailed] = useState(false);
  const [tabs, setTabs] = useState<TabList | null>(null);

  useEffect(() => {
    if (!businessId || !tabsOn) {
      setTabs(null);
      return;
    }
    authedFetch<TabList>(`/businesses/${businessId}/tabs/`)
      .then(setTabs)
      .catch(() => setTabs(null));
  }, [authedFetch, businessId, tabsOn]);

  useEffect(() => {
    if (!businessId) return;
    if (!query.trim() && filter === 'all') {
      setResults(null);
      return;
    }
    let live = true;
    const today = new Intl.DateTimeFormat('en-CA', { timeZone: timezone }).format(new Date());
    const params = new URLSearchParams();
    if (query.trim()) params.set('q', query.trim());
    if (filter === 'paid') params.set('payment_status', 'paid');
    if (filter === 'on_tab') params.set('payment_status', 'on_tab');
    if (filter === 'today') params.set('date', today);
    params.set('status', 'posted');
    const handle = setTimeout(() => {
      authedFetch<{ results: Invoice[] }>(`/businesses/${businessId}/invoices/?${params}`)
        .then((res) => {
          if (!live) return;
          setResults(res.results);
          setFailed(false);
        })
        .catch(() => live && setFailed(true));
    }, 250);
    return () => {
      live = false;
      clearTimeout(handle);
    };
  }, [authedFetch, businessId, query, filter, timezone]);

  const chips: { value: Filter; label: string }[] = [
    { value: 'all', label: s.search.all },
    { value: 'paid', label: s.search.paid },
    ...(tabsOn ? [{ value: 'on_tab' as Filter, label: s.search.onTab }] : []),
    { value: 'today', label: s.search.today },
  ];

  function open(invoice: Invoice) {
    if (invoice.tab_info) router.push(`/tabs/${invoice.tab_info.id}` as never);
    else router.push(`/invoices/${invoice.id}` as never);
  }

  return (
    <View style={styles.stack}>
      <TextField
        label={s.search.placeholder}
        value={query}
        onChangeText={setQuery}
        clearable
        accessibilityLabel={s.search.placeholder}
      />
      <ChoiceChips options={chips} value={filter} onChange={setFilter} />
      {failed ? <Banner kind="error">{s.loadFailed}</Banner> : null}
      {results ? (
        results.length === 0 ? (
          <Small style={styles.muted}>{s.search.none}</Small>
        ) : (
          <View style={styles.stack}>
            {results.map((invoice) => (
              <Pressable
                key={invoice.id}
                accessibilityRole="button"
                accessibilityLabel={`${invoice.number}, ${formatRupees(invoice.total)}`}
                onPress={() => open(invoice)}
                style={styles.row}
              >
                <View style={styles.rowText}>
                  <Body style={styles.bold}>{invoice.number}</Body>
                  <Small style={styles.muted}>
                    {[invoice.customer_name, invoice.tab_info?.room_ref]
                      .filter(Boolean)
                      .join(' · ')}
                  </Small>
                </View>
                <PaymentBadge status={invoice.payment_status} balance={invoice.balance_due} />
                <Body style={styles.bold}>{formatRupees(invoice.total)}</Body>
              </Pressable>
            ))}
          </View>
        )
      ) : null}
      {tabsOn && tabs ? (
        <Pressable
          accessibilityRole="button"
          accessibilityLabel={s.openTabs}
          onPress={() => router.push('/tabs' as never)}
          style={styles.tabsCard}
        >
          <View style={styles.rowText}>
            <Body style={styles.bold}>{s.openTabs}</Body>
            <Small style={styles.muted}>
              {tabs.count === 0 ? s.noTabs : s.openTabsCard(tabs.count, formatRupees(tabs.balance))}
            </Small>
          </View>
          <Icon name="chevronRight" size={20} colour={colours.muted} />
        </Pressable>
      ) : null}
    </View>
  );
}

const styles = StyleSheet.create({
  stack: { gap: spacing.md },
  muted: { color: colours.muted },
  bold: { fontFamily: fonts.bodyExtraBold },
  row: {
    minHeight: MIN_TOUCH_TARGET,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
    padding: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    backgroundColor: colours.card,
  },
  rowText: { flex: 1, minWidth: 0 },
  tabsCard: {
    minHeight: MIN_TOUCH_TARGET,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
    padding: spacing.md,
    borderWidth: 2,
    borderColor: colours.primary,
    borderRadius: radii.md,
    backgroundColor: colours.mint,
  },
});
