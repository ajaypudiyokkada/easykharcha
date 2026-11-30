import React from 'react';
import { StyleSheet, View } from 'react-native';

import { sanitizeGstinInput } from '../forms/gst';
import { strings } from '../strings';
import { colours, spacing } from '../theme/tokens';
import { Checkbox, Small, TextField, Toggle } from '../ui';

const s = strings.gst;

export type GstValues = {
  enabled: boolean;
  name: string;
  gstin: string;
  composition: boolean;
  specified: boolean;
};

export const EMPTY_GST: GstValues = {
  enabled: false,
  name: '',
  gstin: '',
  composition: false,
  specified: false,
};

type Props = {
  value: GstValues;
  onChange: (patch: Partial<GstValues>) => void;
  errors?: { name?: string; gstin?: string };
  /** The business type has stays (shows the "charged above 7,500 a night" tick). */
  hasStay?: boolean;
  /** Bill settings already has its own GSTIN field; signup shows it here. */
  showGstin?: boolean;
};

/** The optional GST block shared by signup and Bill settings: one wording, one set of rules
 * (`forms/gst.ts`). The GSTIN is checked for format only, never against the GST portal. */
export function GstFields({ value, onChange, errors, hasStay, showGstin = true }: Props) {
  return (
    <View style={styles.stack}>
      <Toggle
        value={value.enabled}
        onChange={(enabled) => onChange({ enabled })}
        title={s.toggle}
        helpText={s.toggleHelp}
      />
      {value.enabled ? (
        <>
          <TextField
            label={s.nameLabel}
            value={value.name}
            onChangeText={(name) => onChange({ name })}
            error={errors?.name}
            maxLength={120}
          />
          {showGstin ? (
            <TextField
              label={s.gstinLabel}
              value={value.gstin}
              onChangeText={(text) => onChange({ gstin: sanitizeGstinInput(text) })}
              hint={errors?.gstin ? undefined : s.gstinHint}
              error={errors?.gstin}
              maxLength={15}
            />
          ) : null}
          <Checkbox
            title={s.composition}
            helpText={s.compositionHelp}
            checked={value.composition}
            onChange={(composition) => onChange({ composition })}
          />
          {hasStay ? (
            <Checkbox
              title={s.specified}
              checked={value.specified}
              onChange={(specified) => onChange({ specified })}
            />
          ) : null}
        </>
      ) : null}
      <Small style={styles.muted}>{s.confirmRates}</Small>
    </View>
  );
}

const styles = StyleSheet.create({
  stack: { gap: spacing.md },
  muted: { color: colours.muted },
});
