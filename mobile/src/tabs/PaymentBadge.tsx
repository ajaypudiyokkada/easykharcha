import React from 'react';
import { StyleSheet, View } from 'react-native';

import { formatRupees } from '../format';
import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Small } from '../ui';

const s = strings.tabs;
const LABEL: Record<string, string> = {
  paid: 'Paid',
  on_tab: s.onTab,
  unpaid: 'Unpaid',
};

/** The small status badge of a bill: Paid / On tab / Part paid \u00b7 \u20b9X left / Unpaid. */
export function PaymentBadge({ status, balance }: { status: string; balance?: string }) {
  const text =
    status === 'part_paid'
      ? balance
        ? s.partPaidLeft(formatRupees(balance))
        : 'Part paid'
      : (LABEL[status] ?? status);
  return (
    <View style={styles.badge}>
      <Small style={styles.badgeText}>{text}</Small>
    </View>
  );
}

const styles = StyleSheet.create({
  badge: {
    paddingHorizontal: spacing.sm,
    paddingVertical: 2,
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
    flexShrink: 0,
  },
  badgeText: { color: colours.text, fontFamily: fonts.bodyExtraBold },
});
