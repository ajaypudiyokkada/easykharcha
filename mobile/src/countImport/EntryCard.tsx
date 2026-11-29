import React from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { colours, fonts, radii, spacing, type } from '../theme/tokens';
import { Body, Icon, Small } from '../ui';
import type { IconName } from '../ui/Icon';

type Props = {
  icon: IconName;
  title: string;
  description: string;
  /** A small tag next to the title, only when it is true. */
  badge?: string;
  selected?: boolean;
  onPress: () => void;
};

/** A choice card, drawn like the Record a sale hub's options. Used for "Count manually" and
 * "Import count" at the top of the count screens. */
export function EntryCard({ icon, title, description, badge, selected, onPress }: Props) {
  return (
    <Pressable
      accessibilityRole="button"
      accessibilityLabel={title}
      accessibilityState={{ selected: Boolean(selected) }}
      onPress={onPress}
      style={[styles.option, selected ? styles.optionSelected : null]}
    >
      <View style={styles.optionIcon}>
        <Icon name={icon} size={type.lg} colour={colours.primary} />
      </View>
      <View style={styles.optionCopy}>
        <View style={styles.titleRow}>
          <Body style={styles.optionTitle}>{title}</Body>
          {badge ? (
            <View style={styles.badge}>
              <Small style={styles.badgeText}>{badge}</Small>
            </View>
          ) : null}
        </View>
        <Small style={styles.optionDesc}>{description}</Small>
      </View>
      <Icon name="chevronRight" size={20} colour={colours.muted} />
    </Pressable>
  );
}

const styles = StyleSheet.create({
  option: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    minHeight: 84,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.lg,
    paddingVertical: spacing.sm,
    paddingHorizontal: spacing.md,
    backgroundColor: colours.card,
  },
  optionSelected: { borderColor: colours.primary },
  optionIcon: {
    width: 44,
    height: 44,
    borderRadius: radii.md,
    backgroundColor: colours.mint,
    alignItems: 'center',
    justifyContent: 'center',
  },
  optionCopy: { flex: 1, minWidth: 0, gap: 2 },
  titleRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.sm, flexWrap: 'wrap' },
  optionTitle: { fontFamily: fonts.bodyExtraBold },
  optionDesc: { color: colours.muted },
  badge: {
    minHeight: 24,
    justifyContent: 'center',
    paddingHorizontal: spacing.sm,
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
  },
  badgeText: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
});
