import React from 'react';
import { Platform, StyleSheet, View } from 'react-native';

import { strings } from '../strings';
import { colours, fonts, radii, spacing, type } from '../theme/tokens';
import { CONTROL_HEIGHT } from '../ui/constants';
import { Small } from '../ui/Text';
import { TextField } from '../ui/TextField';

const sp = strings.purchase;

type Props = {
  label: string;
  /** A local date and time as `YYYY-MM-DDTHH:mm`. */
  value: string;
  onChange: (value: string) => void;
  error?: string;
};

function parts(value: string): Date | null {
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? null : date;
}

/** "Today, 4:52 pm", "Yesterday, 9:10 am" or "12 Dec, 4:52 pm" — never the raw ISO text. */
export function friendlyDateTime(value: string, now: Date = new Date()): string {
  const date = parts(value);
  if (!date) return '';
  const time = new Intl.DateTimeFormat('en-IN', { hour: 'numeric', minute: '2-digit' })
    .format(date)
    .toLowerCase();
  const startOf = (d: Date) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const days = Math.round((startOf(now) - startOf(date)) / 86400000);
  if (days === 0) return `${sp.today}, ${time}`;
  if (days === 1) return `${sp.yesterday}, ${time}`;
  const day = new Intl.DateTimeFormat('en-IN', { day: 'numeric', month: 'short' }).format(date);
  return `${day}, ${time}`;
}

/** A date and time picker: the browser's own `<input type="datetime-local">` on web (phones get
 * their native picker), with the chosen moment written out beneath it ("Today, 4:52 pm"). Native
 * falls back to a plain text field. */
export function DateTimeField({ label, value, onChange, error }: Props) {
  if (Platform.OS !== 'web') {
    return <TextField label={label} value={value} onChangeText={onChange} error={error} />;
  }
  const inputProps = {
    type: 'datetime-local',
    value,
    'aria-label': label,
    'aria-invalid': error ? true : undefined,
    onChange: (event: { target: { value: string } }) => onChange(event.target.value),
    style: {
      width: '100%',
      boxSizing: 'border-box',
      minHeight: CONTROL_HEIGHT,
      padding: `0 ${spacing.md}px`,
      border: `2px solid ${error ? colours.danger : colours.mint}`,
      borderRadius: radii.md,
      background: colours.card,
      color: colours.text,
      fontFamily: fonts.body,
      fontSize: type.md,
    },
  };
  return (
    <View style={styles.wrap}>
      <Small style={styles.label}>{label}</Small>
      {React.createElement('input', inputProps)}
      <Small style={styles.friendly}>{friendlyDateTime(value)}</Small>
      {error ? <Small style={styles.error}>{error}</Small> : null}
    </View>
  );
}

const styles = StyleSheet.create({
  wrap: { gap: spacing.xs, minWidth: 0 },
  label: { fontFamily: fonts.bodyExtraBold, color: colours.text },
  friendly: { color: colours.muted },
  error: { color: colours.danger, fontFamily: fonts.bodyExtraBold },
});
