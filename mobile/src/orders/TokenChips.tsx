import React from 'react';
import { StyleSheet, View } from 'react-native';

import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Small } from '../ui';

const s = strings.orderBits;

export type TokenLike = { id: number; display: string; status: string; delivered: boolean };

/** Staff wording: Preparing (open), Ready (done, not delivered), Delivered. */
export function tokenStatusText(token: TokenLike): string {
  if (token.status === 'cancelled') return s.tokenCancelled;
  if (token.status === 'open') return s.tokenPreparing;
  return token.delivered ? s.tokenDelivered : s.tokenReady;
}

function statusColour(token: TokenLike): string {
  if (token.status === 'cancelled') return colours.muted;
  if (token.status === 'open') return colours.warning;
  return token.delivered ? colours.muted : colours.success;
}

/** One chip: "T-042 Delivered". The wording carries the meaning; the colour only backs it up. */
export function TokenChip({ token }: { token: TokenLike }) {
  const colour = statusColour(token);
  return (
    <View style={[styles.chip, { borderColor: colour }]}>
      <Small style={[styles.text, { color: colour }]}>
        {token.display} {tokenStatusText(token)}
      </Small>
    </View>
  );
}

export function TokenChips({ tokens }: { tokens: TokenLike[] }) {
  if (tokens.length === 0) return null;
  return (
    <View style={styles.row}>
      {tokens.map((token) => (
        <TokenChip key={token.id} token={token} />
      ))}
    </View>
  );
}

const styles = StyleSheet.create({
  row: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.xs },
  chip: {
    minHeight: 24,
    justifyContent: 'center',
    paddingHorizontal: spacing.sm,
    borderRadius: radii.pill,
    borderWidth: 1,
    backgroundColor: colours.card,
  },
  text: { fontFamily: fonts.bodyExtraBold },
});
