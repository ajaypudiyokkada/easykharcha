import React from 'react';
import { ActivityIndicator, Pressable, StyleSheet, type GestureResponderEvent } from 'react-native';

import { colours, fonts, radii, spacing, type } from '../theme/tokens';
import { CONTROL_HEIGHT } from './constants';
import { Body } from './Text';

export type ButtonVariant = 'primary' | 'secondary' | 'outline' | 'danger' | 'link';

type Props = {
  label: string;
  onPress?: (event: GestureResponderEvent) => void;
  variant?: ButtonVariant;
  disabled?: boolean;
  loading?: boolean;
  /** Overrides the primary variant's background — e.g. a business's own brand colour on /home,
   * already run through ensureContrast. Ignored for secondary/link variants. */
  colour?: string;
  /** Pairs with `colour` — the text/spinner colour that reads clearly on it (see bestTextOn). */
  textColour?: string;
  /** Half-width use (two buttons side by side): tighter padding and a slightly smaller label, and it
   * fills the height of its cell so a pair stays the same height. */
  compact?: boolean;
};

/**
 * `.btn` in the kit: full width, pill-shaped, min-height 52. `disabled` and `loading` are states of
 * any variant, not separate variants — the kit's `.btn-disabled` is just what a disabled primary
 * button looks like.
 */
export function Button({
  label,
  onPress,
  variant = 'primary',
  disabled = false,
  loading = false,
  colour,
  textColour,
  compact = false,
}: Props) {
  const isDisabled = disabled || loading;
  const colourOverride = variant === 'primary' && colour ? { backgroundColor: colour } : null;
  const textColourOverride = variant === 'primary' && textColour ? { color: textColour } : null;

  return (
    <Pressable
      accessibilityRole="button"
      accessibilityState={{ disabled: isDisabled, busy: loading }}
      disabled={isDisabled}
      onPress={onPress}
      style={({ pressed }) => [
        styles.base,
        compact ? styles.compact : null,
        variantStyles[variant],
        colourOverride,
        isDisabled && variant !== 'link' ? styles.disabled : null,
        pressed && !isDisabled ? styles.pressed : null,
      ]}
    >
      {loading ? (
        <ActivityIndicator
          size="small"
          color={
            textColour ??
            (variant === 'primary'
              ? colours.card
              : variant === 'danger'
                ? colours.danger
                : colours.primary)
          }
          accessibilityLabel="Loading"
        />
      ) : null}
      <Body
        style={[
          styles.label,
          compact ? styles.labelCompact : null,
          textStyles[variant],
          textColourOverride,
          isDisabled && variant !== 'link' ? styles.disabledLabel : null,
        ]}
      >
        {label}
      </Body>
    </Pressable>
  );
}

const styles = StyleSheet.create({
  base: {
    width: '100%',
    minHeight: CONTROL_HEIGHT,
    borderRadius: radii.pill,
    borderWidth: 2,
    borderColor: 'transparent',
    paddingHorizontal: spacing.xl,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    gap: spacing.sm,
  },
  compact: { paddingHorizontal: spacing.sm, flexGrow: 1 },
  pressed: {
    opacity: 0.85,
  },
  disabled: {
    backgroundColor: colours.mint,
    borderColor: 'transparent',
  },
  disabledLabel: {
    color: colours.muted,
  },
  labelCompact: { fontSize: type.sm },
  label: {
    fontFamily: fonts.bodyExtraBold,
    fontSize: type.md,
    textAlign: 'center',
  },
});

// All three keep the same full-width, 52px, pill-shaped base — the kit's .btn-link is still a .btn,
// just transparent. It is not a smaller text link.
const variantStyles = StyleSheet.create({
  primary: { backgroundColor: colours.primary },
  // The one outlined style is green (the app has no purple outline); danger is red, for actions that
  // cancel or remove something.
  secondary: { backgroundColor: colours.card, borderColor: colours.primary },
  outline: { backgroundColor: colours.card, borderColor: colours.primary },
  danger: { backgroundColor: colours.card, borderColor: colours.danger },
  link: { backgroundColor: 'transparent' },
});

const textStyles = StyleSheet.create({
  primary: { color: colours.card },
  secondary: { color: colours.text },
  outline: { color: colours.text },
  danger: { color: colours.danger },
  link: { color: colours.primary },
});
