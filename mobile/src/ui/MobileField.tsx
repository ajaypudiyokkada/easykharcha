import React, { useState } from 'react';
import { StyleSheet, Text, View } from 'react-native';

import { cleanMobile, sanitizeMobileInput } from '../forms/contact';
import { strings } from '../strings';
import { colours, fonts, spacing, type } from '../theme/tokens';
import { CONTROL_HEIGHT } from './constants';
import { TextField, type TextFieldProps } from './TextField';

type Props = Omit<
  TextFieldProps,
  'left' | 'right' | 'keyboardType' | 'maxLength' | 'secureTextEntry' | 'onBlur'
> & {
  /** The fixed "+91" prefix (the kit's field); off for a plain phone box such as a customer's. */
  prefix?: boolean;
  /** An empty value is fine (an optional phone) and never shows the format error. */
  optional?: boolean;
};

/**
 * §3 in the kit: a `TextField` with a phone keypad and the app's ONE mobile rule
 * (`forms/contact.ts`): what is typed or pasted is cleaned as it goes ("+91 98450 12345" becomes
 * 9845012345), the field holds at most 10 digits, and "Enter a valid 10-digit mobile number" shows
 * on blur, not on every keystroke. A message from the caller (the server, or a submit) wins.
 * `keyboardType="phone-pad"` is what react-native-web turns into `inputMode="tel"`.
 */
export function MobileField({
  prefix = true,
  optional = true,
  error,
  value,
  onChangeText,
  ...rest
}: Props) {
  const [touched, setTouched] = useState(false);
  const wrong = touched && value !== '' && cleanMobile(value) === null;
  const empty = touched && value === '' && !optional;
  const shown = error ?? (wrong || empty ? strings.validation.mobile : undefined);
  return (
    <TextField
      {...rest}
      value={value}
      onChangeText={(text) => onChangeText(sanitizeMobileInput(text))}
      onBlur={() => setTouched(true)}
      error={shown}
      keyboardType="phone-pad"
      autoComplete="tel"
      left={
        prefix ? (
          <View style={styles.prefix}>
            <Text style={styles.prefixText}>+91</Text>
          </View>
        ) : undefined
      }
    />
  );
}

const styles = StyleSheet.create({
  prefix: {
    minHeight: CONTROL_HEIGHT,
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
    borderRightWidth: 2,
    borderRightColor: colours.mint,
  },
  prefixText: {
    color: colours.text,
    fontFamily: fonts.bodyExtraBold,
    fontSize: type.md,
  },
});
