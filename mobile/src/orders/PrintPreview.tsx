import React from 'react';
import { StyleSheet, View } from 'react-native';

import type { BillSize } from '../invoices/print';
import { sampleBillDocument, sampleReceiptLines, sampleSlip } from '../invoices/printSamples';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Small } from '../ui';

/** Paper width on screen, in the same proportion as the real paper (the roll widths are 58 and 80). */
const PAPER_WIDTH: Record<BillSize, number> = { '58': 116, '80': 160, a5: 150, a4: 210 };

/** A small picture of what will come out: the Kitchen slip, or the Bill, at the chosen width. Sample
 * words only. Black on white, like the paper. */
export function PrintPreview({
  kind,
  size,
  businessName,
}: {
  kind: 'slip' | 'bill';
  size: BillSize;
  businessName: string;
}) {
  const paper = [styles.paper, { width: PAPER_WIDTH[size] }];
  const roll = size === '58' || size === '80';

  if (kind === 'slip') {
    const slip = sampleSlip(businessName);
    return (
      <View
        style={paper}
        accessibilityElementsHidden
        importantForAccessibility="no-hide-descendants"
      >
        <Small style={styles.centre}>{slip.business}</Small>
        <Small style={[styles.centre, styles.token]}>{slip.token}</Small>
        <Small style={[styles.centre, styles.bold]}>{slip.label}</Small>
        <Small style={styles.centre}>{slip.typeText}</Small>
        {slip.items.map((item) => (
          <Small key={item.name} style={styles.bold}>
            {item.quantity} × {item.name}
          </Small>
        ))}
      </View>
    );
  }

  if (roll) {
    return (
      <View
        style={paper}
        accessibilityElementsHidden
        importantForAccessibility="no-hide-descendants"
      >
        <Small style={styles.mono}>{sampleReceiptLines(businessName, size).join('\n')}</Small>
      </View>
    );
  }

  const doc = sampleBillDocument(businessName);
  return (
    <View
      style={[paper, styles.sheet]}
      accessibilityElementsHidden
      importantForAccessibility="no-hide-descendants"
    >
      <Small style={styles.bold}>{doc.header[0]}</Small>
      <Small style={styles.tiny}>{doc.meta.join('   ')}</Small>
      {doc.rows.map((row) => (
        <View key={row.name} style={styles.docRow}>
          <Small style={styles.tiny}>{row.name}</Small>
          <Small style={styles.tiny}>{row.amount}</Small>
        </View>
      ))}
      {doc.totals.map((row) => (
        <View key={row.label} style={styles.docRow}>
          <Small style={[styles.tiny, row.strong ? styles.bold : null]}>{row.label}</Small>
          <Small style={[styles.tiny, row.strong ? styles.bold : null]}>{row.value}</Small>
        </View>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  paper: {
    gap: 2,
    padding: spacing.sm,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colours.muted,
    backgroundColor: colours.card,
  },
  sheet: { minHeight: 150 },
  centre: { textAlign: 'center', color: colours.text },
  bold: { fontFamily: fonts.bodyExtraBold, color: colours.text },
  token: { fontFamily: fonts.bodyExtraBold, fontSize: 28, lineHeight: 32 },
  mono: { fontFamily: 'monospace', fontSize: 6, lineHeight: 8, color: colours.text },
  tiny: { fontSize: 8, lineHeight: 11, color: colours.text },
  docRow: { flexDirection: 'row', justifyContent: 'space-between', gap: spacing.xs },
});
