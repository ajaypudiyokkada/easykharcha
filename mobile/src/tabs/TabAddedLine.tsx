import React, { useEffect, useState } from 'react';
import { StyleSheet } from 'react-native';

import type { Invoice } from '../api/invoices';
import type { TabDetail } from '../api/tabs';
import { useAuth } from '../auth/AuthContext';
import { formatRupees } from '../format';
import { strings } from '../strings';
import { colours } from '../theme/tokens';
import { Body } from '../ui';

/** Subtitle for a bill saved on a tab: "Not paid yet · Asha's tab (Room 104) · Tab total ₹850". */
export function TabAddedLine({ invoice }: { invoice: Invoice }) {
  const { authedFetch, businesses } = useAuth();
  const businessId = businesses[0]?.id;
  const info = invoice.tab_info;
  const [total, setTotal] = useState<string | null>(null);
  useEffect(() => {
    if (!businessId || !info) return;
    authedFetch<TabDetail>(`/businesses/${businessId}/tabs/${info.id}/`)
      .then((tab) => setTotal(tab.balance))
      .catch(() => setTotal(null));
  }, [authedFetch, businessId, info]);
  if (!info) return null;
  return (
    <Body style={styles.muted}>
      {strings.tabs.addedSubtitle(
        info.guest_name,
        info.room_ref,
        total === null ? '' : formatRupees(total),
      )}
    </Body>
  );
}

const styles = StyleSheet.create({ muted: { color: colours.muted } });
