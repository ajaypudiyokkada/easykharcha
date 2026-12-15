import React from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { colours, fonts, spacing } from '../theme/tokens';
import { Body, Card, Heading, Icon, type IconName, Skeleton, Small } from '../ui';

export type BlockLine = { text: string; colour?: string; onPress?: () => void };

type Props = {
  title: string;
  icon: IconName;
  /** The block's one big number (or a short status such as "Not enough data yet"). */
  headline: string;
  /** A status headline can carry a colour (a missed count is warning-coloured). */
  headlineColour?: string;
  /** A sentence-long status ("Closing count due by...") is a smaller heading than a number. */
  headlineSmall?: boolean;
  lines?: BlockLine[];
  /** Shown instead of buttons when the plan doesn't include this (the number still shows). */
  note?: string;
  /** Put the buttons side by side (a wide screen), so the block stays short. */
  row?: boolean;
  children?: React.ReactNode;
};

/** One of the four "Today" blocks on Home: title, today's number, a few detail lines and the main
 * button(s). Compact on purpose so the four fit a laptop window without scrolling. */
export function TodayBlock({
  title,
  icon,
  headline,
  headlineColour,
  headlineSmall,
  lines,
  note,
  row,
  children,
}: Props) {
  return (
    <Card style={styles.card}>
      <View style={styles.titleRow}>
        <Icon name={icon} size={18} colour={colours.primary} />
        <Small style={styles.title}>{title}</Small>
      </View>
      {headline ? (
        <Heading
          level={headlineSmall ? 3 : 2}
          style={headlineColour ? { color: headlineColour } : undefined}
        >
          {headline}
        </Heading>
      ) : null}
      <View style={styles.lines}>
        {(lines ?? []).map((line) =>
          line.onPress ? (
            <Pressable
              key={line.text}
              accessibilityRole="link"
              onPress={line.onPress}
              style={styles.lineLink}
            >
              <Small style={styles.linkText}>{line.text}</Small>
            </Pressable>
          ) : (
            <Small
              key={line.text}
              style={
                line.colour ? { color: line.colour, fontFamily: fonts.bodyExtraBold } : styles.line
              }
            >
              {line.text}
            </Small>
          ),
        )}
      </View>
      {note ? <Body style={styles.note}>{note}</Body> : null}
      {children ? (
        <View style={[styles.actions, row ? styles.actionsRow : null]}>{children}</View>
      ) : null}
    </Card>
  );
}

/** A grey placeholder in a block's place while its numbers load, so all four blocks appear together
 * instead of one at a time. */
export function TodayBlockSkeleton() {
  return (
    <Card style={styles.card}>
      <Skeleton width="40%" height={14} />
      <Skeleton width="60%" height={28} />
      <Skeleton width="80%" height={14} />
      <Skeleton height={52} />
    </Card>
  );
}

const styles = StyleSheet.create({
  card: { gap: spacing.xs, flexGrow: 1, minWidth: 0 },
  titleRow: { flexDirection: 'row', alignItems: 'center', gap: spacing.xs },
  title: { color: colours.muted, fontFamily: fonts.bodyExtraBold },
  lines: { gap: 2 },
  line: { color: colours.muted },
  note: { color: colours.muted },
  lineLink: { minHeight: 32, justifyContent: 'center' },
  linkText: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  actions: { gap: spacing.xs, marginTop: spacing.xs },
  actionsRow: { flexDirection: 'row', flexWrap: 'wrap' },
});
