import React from 'react';
import { StyleSheet, View } from 'react-native';

import type { CountImport, ReadyDraft } from '../api/countImports';
import { strings } from '../strings';
import { colours, spacing } from '../theme/tokens';
import { Body, Button, Heading, Icon } from '../ui';

const s = strings.importCount.ready;

/** Step SC-6 placeholder for the end of this part: the sheet is read, "N lines read". Part 2 replaces
 * this component with the review screen (same props), so the route needs no change. */
export function ReadyStage({
  imp,
  busy,
  onBack,
}: {
  imp: CountImport;
  busy: boolean;
  onBack: () => void;
}) {
  const lines = (imp.draft as ReadyDraft | undefined)?.lines ?? [];
  return (
    <View style={styles.page}>
      <View style={styles.icon}>
        <Icon name="success" size={32} colour={colours.card} />
      </View>
      <Heading level={2}>{s.lines(lines.length)}</Heading>
      <Body style={styles.muted}>{s.note}</Body>
      <Button label={s.back} variant="secondary" onPress={onBack} loading={busy} />
    </View>
  );
}

const styles = StyleSheet.create({
  page: { gap: spacing.md, paddingVertical: spacing.lg },
  muted: { color: colours.muted },
  icon: {
    width: 56,
    height: 56,
    borderRadius: 999,
    backgroundColor: colours.success,
    alignItems: 'center',
    justifyContent: 'center',
  },
});
