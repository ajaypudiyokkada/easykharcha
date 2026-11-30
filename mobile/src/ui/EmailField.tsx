import React, { useState } from 'react';

import { cleanEmail, EMAIL_MAX } from '../forms/contact';
import { strings } from '../strings';
import { TextField, type TextFieldProps } from './TextField';

type Props = Omit<TextFieldProps, 'keyboardType' | 'maxLength' | 'onBlur' | 'secureTextEntry'>;

/** A `TextField` with the app's ONE email rule (`forms/contact.ts`): email keypad, spaces are not
 * typed, and "Enter a valid email address" shows on blur. Empty is fine (the field is optional). */
export function EmailField({ error, value, onChangeText, ...rest }: Props) {
  const [touched, setTouched] = useState(false);
  const wrong = touched && value.trim() !== '' && cleanEmail(value) === null;
  return (
    <TextField
      {...rest}
      value={value}
      onChangeText={(text) => onChangeText(text.replace(/\s/g, ''))}
      onBlur={() => setTouched(true)}
      error={error ?? (wrong ? strings.validation.email : undefined)}
      keyboardType="email-address"
      autoComplete="email"
      maxLength={EMAIL_MAX}
    />
  );
}
