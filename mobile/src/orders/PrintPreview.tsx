import React from 'react';
import { StyleSheet, View } from 'react-native';

import {
  MONO,
  PRINT_FONT,
  ROLL_COLUMNS,
  SLIP_ITEM_FONT,
  SLIP_LABEL_FONT,
  SLIP_TOKEN_FONT,
  type BillSize,
} from '../invoices/print';
import { sampleBillDocument, sampleReceiptLines, sampleSlip } from '../invoices/printSamples';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Small } from '../ui';

/** A5 and A4 are drawn at a fixed width; a roll is drawn from its characters per line. */
const SHEET_WIDTH = { a5: 150, a4: 210 } as const;
/** The whole roll preview is the printed type scaled by this, so 58 mm is 32/48 (about 0.67) of the
 * 80 mm picture with exactly the same look, only narrower. */
const SCALE = 0.9;
const PAD = spacing.sm;

/** A small picture of what will come out: the Kitchen slip, or the Bill, at the chosen width. Sample
 * words only. Black on white, like the paper. A roll is laid out at its real characters per line
 * (32 on 58 mm, 48 on 80 mm), so a short line like "1 × Chicken Biryani" sits on one line at both. */
export function PrintPreview({
  kind,
  size,
  businessName,
}: {
  kind: 'slip' | 'bill';
  size: BillSize;
  businessName: string;
}) {
  const hidden = {
    accessibilityElementsHidden: true,
    importantForAccessibility: 'no-hide-descendants' as const,
  };

  if (size === '58' || size === '80') {
    const base = PRINT_FONT * SCALE;
    const width = ROLL_COLUMNS[size] * 0.6 * base + 2 * PAD + 2;
    const mono = { fontFamily: MONO, fontSize: base, lineHeight: base * 1.35 };

    if (kind === 'bill') {
      return (
        <View style={[styles.paper, { width }]} {...hidden}>
          <Small style={[styles.ink, mono]}>
            {sampleReceiptLines(businessName, size).join('\n')}
          </Small>
        </View>
      );
    }

    const slip = sampleSlip(businessName);
    const item = SLIP_ITEM_FONT * SCALE;
    return (
      <View style={[styles.paper, { width }]} {...hidden}>
        <Small style={[styles.ink, styles.centre, mono]}>{slip.business}</Small>
        <Small
          style={[
            styles.ink,
            styles.centre,
            styles.bold,
            { fontSize: SLIP_TOKEN_FONT * SCALE, lineHeight: SLIP_TOKEN_FONT * SCALE * 1.1 },
          ]}
        >
          {slip.token}
        </Small>
        <Small
          style={[
            styles.ink,
            styles.centre,
            styles.bold,
            { fontFamily: MONO, fontSize: SLIP_LABEL_FONT * SCALE },
          ]}
        >
          {slip.label}
        </Small>
        <Small style={[styles.ink, styles.centre, mono]}>{slip.time}</Small>
        <Small
          style={[styles.ink, styles.centre, styles.bold, { fontFamily: MONO, fontSize: item }]}
        >
          {slip.typeText}
        </Small>
        <View style={styles.rule} />
        {slip.items.map((row) => (
          <View key={row.name} style={styles.itemRow}>
            <Small style={[styles.ink, styles.bold, { fontFamily: MONO, fontSize: item }]}>
              {row.quantity} ×
            </Small>
            <Small
              style={[
                styles.ink,
                styles.bold,
                styles.itemName,
                { fontFamily: MONO, fontSize: item },
              ]}
            >
              {row.name}
            </Small>
          </View>
        ))}
      </View>
    );
  }

  const doc = sampleBillDocument(businessName);
  return (
    <View style={[styles.paper, styles.sheet, { width: SHEET_WIDTH[size] }]} {...hidden}>
      <Small style={[styles.ink, styles.bold]}>{doc.header[0]}</Small>
      <Small style={[styles.ink, styles.tiny]}>{doc.meta.join('   ')}</Small>
      {doc.rows.map((row) => (
        <View key={row.name} style={styles.docRow}>
          <Small style={[styles.ink, styles.tiny]}>{row.name}</Small>
          <Small style={[styles.ink, styles.tiny]}>{row.amount}</Small>
        </View>
      ))}
      {doc.totals.map((row) => (
        <View key={row.label} style={styles.docRow}>
          <Small style={[styles.ink, styles.tiny, row.strong ? styles.bold : null]}>
            {row.label}
          </Small>
          <Small style={[styles.ink, styles.tiny, row.strong ? styles.bold : null]}>
            {row.value}
          </Small>
        </View>
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  paper: {
    gap: 2,
    padding: PAD,
    borderRadius: radii.sm,
    borderWidth: 1,
    borderColor: colours.muted,
    backgroundColor: colours.card,
  },
  sheet: { minHeight: 150 },
  ink: { color: colours.text },
  centre: { textAlign: 'center' },
  bold: { fontFamily: fonts.bodyExtraBold, fontWeight: '700' },
  tiny: { fontSize: 8, lineHeight: 11 },
  rule: { borderTopWidth: 1, borderStyle: 'dashed', borderColor: colours.text, marginVertical: 2 },
  itemRow: { flexDirection: 'row', gap: spacing.xs, alignItems: 'flex-start' },
  itemName: { flex: 1, minWidth: 0 },
  docRow: { flexDirection: 'row', justifyContent: 'space-between', gap: spacing.xs },
});
