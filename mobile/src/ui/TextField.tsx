import React, { useId, useRef, useState } from 'react';
import {
  Platform,
  Pressable,
  StyleSheet,
  TextInput,
  View,
  type KeyboardTypeOptions,
  type TextInputProps,
} from 'react-native';

import { colours, fonts, radii, spacing, type } from '../theme/tokens';
import { CONTROL_HEIGHT } from './constants';
import { Icon } from './Icon';
import { Muted, Small } from './Text';

export type TextFieldProps = {
  label: string;
  value: string;
  onChangeText: (text: string) => void;
  placeholder?: string;
  hint?: string;
  error?: string;
  success?: string;
  secureTextEntry?: boolean;
  keyboardType?: KeyboardTypeOptions;
  autoComplete?: TextInputProps['autoComplete'];
  maxLength?: number;
  /** Called when the field loses focus (used to validate on blur, not on every keystroke). */
  onBlur?: () => void;
  autoFocus?: boolean;
  editable?: boolean;
  /** e.g. the fixed "+91" prefix `MobileField` renders. */
  left?: React.ReactNode;
  /** e.g. the Show/Hide toggle `PasswordField` renders. */
  right?: React.ReactNode;
  /** Overrides the `label`-derived accessibility name — for a repeated field across rows (e.g. the
   * menu-scan review list's per-dish Name/Price fields) where every row shares the same visible
   * label but needs a distinct one for a screen reader. */
  accessibilityLabel?: string;
  /** Search boxes: show an "x" inside the right end while there is text. Tapping it empties the
   * box and keeps focus (and the keyboard) in it. Hidden when the box is empty. */
  clearable?: boolean;
  clearLabel?: string;
  /** A name that may be long (a dish): the text wraps over two lines instead of being cut off. Still
   * one line of data — Enter never adds a line break. */
  wrap?: boolean;
};

/**
 * `.field` / `.input-wrap` in the kit — label, hint, and the five states (empty, focused, filled,
 * error, success). `MobileField` and `PasswordField` are thin configurations of this, not separate
 * implementations, so the border/focus/error chrome exists in exactly one place.
 */
export const TextField = React.forwardRef<TextInput, TextFieldProps>(function TextField(
  {
    label,
    value,
    onChangeText,
    placeholder,
    hint,
    error,
    success,
    secureTextEntry,
    keyboardType,
    autoComplete,
    maxLength,
    onBlur,
    autoFocus,
    editable = true,
    left,
    right,
    accessibilityLabel,
    clearable,
    clearLabel = 'Clear search',
    wrap,
  },
  ref,
) {
  const inputRef = useRef<TextInput | null>(null);
  const setRefs = (node: TextInput | null) => {
    inputRef.current = node;
    if (typeof ref === 'function') ref(node);
    else if (ref) ref.current = node;
  };
  const [focused, setFocused] = useState(false);
  const statusId = useId();

  const status = error
    ? 'error'
    : success
      ? 'success'
      : focused
        ? 'focused'
        : value
          ? 'filled'
          : 'empty';

  return (
    <View style={styles.field}>
      <Small accessibilityRole="none" style={styles.label}>
        {label}
      </Small>

      <View style={[styles.inputWrap, wrapStatusStyles[status]]}>
        {left}
        <TextInput
          ref={setRefs}
          value={value}
          onChangeText={wrap ? (text) => onChangeText(text.replace(/\n/g, ' ')) : onChangeText}
          multiline={wrap}
          numberOfLines={wrap ? 2 : undefined}
          placeholder={placeholder}
          placeholderTextColor={colours.muted}
          secureTextEntry={secureTextEntry}
          keyboardType={keyboardType}
          autoComplete={autoComplete}
          maxLength={maxLength}
          autoFocus={autoFocus}
          editable={editable}
          onFocus={() => setFocused(true)}
          onBlur={() => {
            setFocused(false);
            onBlur?.();
          }}
          style={wrap ? [styles.input, styles.inputWrap2] : styles.input}
          accessibilityLabel={accessibilityLabel ?? label}
          // Cross-platform aria-* prop aliases (RN 0.71+): map to the real DOM attribute on web, and
          // to the native accessibility description on iOS/Android.
          aria-invalid={Boolean(error)}
          aria-describedby={error || success || hint ? statusId : undefined}
        />
        {clearable && value !== '' ? (
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={clearLabel}
            hitSlop={4}
            style={styles.clearButton}
            onPress={() => {
              onChangeText('');
              inputRef.current?.focus();
            }}
          >
            <Icon name="close" size={type.md} colour={colours.muted} />
          </Pressable>
        ) : null}
        {right}
      </View>

      {error ? (
        <View nativeID={statusId} style={styles.status} accessibilityLiveRegion="polite">
          <Icon name="error" size={type.md} colour={colours.danger} />
          <Small style={styles.errorText}>{error}</Small>
        </View>
      ) : success ? (
        <View nativeID={statusId} style={styles.status} accessibilityLiveRegion="polite">
          <Icon name="success" size={type.md} colour={colours.success} />
          <Small style={styles.successText}>{success}</Small>
        </View>
      ) : hint ? (
        <Muted size="sm" nativeID={statusId}>
          {hint}
        </Muted>
      ) : null}
    </View>
  );
});

const styles = StyleSheet.create({
  clearButton: {
    width: 40,
    height: 40,
    alignItems: 'center',
    justifyContent: 'center',
  },
  field: {
    gap: spacing.sm,
    minWidth: 0,
    maxWidth: '100%',
  },
  label: {
    fontFamily: fonts.bodyExtraBold,
    fontSize: type.md,
  },
  inputWrap: {
    minHeight: CONTROL_HEIGHT,
    flexDirection: 'row',
    alignItems: 'center',
    backgroundColor: colours.card,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    overflow: 'hidden',
  },
  inputWrap2: {
    minHeight: 64,
    paddingVertical: spacing.sm,
    textAlignVertical: 'top',
  },
  input: {
    flex: 1,
    minWidth: 0,
    minHeight: spacing.huge,
    paddingHorizontal: spacing.md,
    color: colours.text,
    fontFamily: fonts.body,
    fontSize: type.md,
  },
  status: {
    flexDirection: 'row',
    alignItems: 'flex-start',
    gap: spacing.sm,
  },
  errorText: {
    flex: 1,
    color: colours.danger,
    fontFamily: fonts.bodyExtraBold,
  },
  successText: {
    flex: 1,
    color: colours.success,
    fontFamily: fonts.bodyExtraBold,
  },
});

// `.input-wrap.focused{border-color:primary;outline:3px solid mint}` — the outline ring is a
// web-only CSS concept with no typed ViewStyle equivalent in React Native core, so it's added only
// on web (where react-native-web renders a real CSS outline); native platforms get the border-colour
// change alone, which is still a clear, visible focus state.
const webFocusRing =
  Platform.OS === 'web'
    ? ({ outlineWidth: 3, outlineColor: colours.mint, outlineStyle: 'solid' } as Record<
        string,
        unknown
      >)
    : {};

const wrapStatusStyles = StyleSheet.create({
  empty: {},
  filled: {},
  focused: { borderColor: colours.primary, ...webFocusRing },
  error: { borderColor: colours.danger },
  success: { borderColor: colours.success },
});
