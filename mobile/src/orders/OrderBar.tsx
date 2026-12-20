import React, { type ReactNode } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';
import { useSafeAreaInsets } from 'react-native-safe-area-context';

import { colours, fonts, spacing } from '../theme/tokens';
import { Body, Icon } from '../ui';
import { MIN_TOUCH_TARGET } from '../ui/constants';

/** Phone only: always visible at the bottom. The left part opens the order; the button takes payment. */
export function OrderBar({
  summary,
  actions,
  stacked,
  onOpen,
}: {
  summary: string;
  actions: ReactNode;
  stacked: boolean;
  onOpen: () => void;
}) {
  const insets = useSafeAreaInsets();
  return (
    <View
      style={[
        styles.stickyBar,
        stacked ? styles.stickyStacked : null,
        { paddingBottom: spacing.sm + insets.bottom },
      ]}
    >
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={summary}
        onPress={onOpen}
        style={styles.stickyLeft}
      >
        <Body style={styles.bold} numberOfLines={1}>
          {summary}
        </Body>
        <Icon name="chevronDown" size={20} colour={colours.muted} />
      </Pressable>
      <View style={stacked ? styles.stickyButtonFull : styles.stickyButton}>{actions}</View>
    </View>
  );
}

const styles = StyleSheet.create({
  bold: { fontFamily: fonts.bodyExtraBold },
  stickyBar: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    padding: spacing.sm,
    backgroundColor: colours.card,
    borderTopWidth: 2,
    borderTopColor: colours.mint,
  },
  stickyLeft: {
    flex: 1,
    minWidth: 0,
    minHeight: MIN_TOUCH_TARGET,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.xs,
  },
  stickyButton: { flexShrink: 0 },
  stickyStacked: { flexDirection: 'column', alignItems: 'stretch' },
  stickyButtonFull: { alignSelf: 'stretch' },
});
