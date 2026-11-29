import React, { useMemo, useState } from 'react';
import { StyleSheet, View } from 'react-native';

import type { GuessedMapping, MappingColumns, MappingDraft } from '../api/countImports';
import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Banner, Body, Button, Heading, Small, Toggle } from '../ui';

const s = strings.importCount.mapping;

type Field = 'name' | 'quantity' | 'unit' | 'category';
type Chosen = Record<Field, number | null>;

const LETTERS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZ';

function columnLetter(index: number): string {
  return index < LETTERS.length ? LETTERS[index] : String(index + 1);
}

function fromGuess(guess: GuessedMapping): Chosen {
  return {
    name: guess.name ?? null,
    quantity: guess.quantity ?? null,
    unit: guess.unit ?? null,
    category: guess.category ?? null,
  };
}

function looksNumeric(text: string | undefined): boolean {
  return text !== undefined && text.trim() !== '' && !Number.isNaN(Number(text.replace(',', '.')));
}

type Props = {
  draft: MappingDraft;
  busy: boolean;
  /** A message from the last attempt to continue (missing columns, nothing found). */
  error: string | null;
  onContinue: (body: { sheet: string; header_row: number; columns: MappingColumns }) => void;
  onBack: () => void;
};

/** Step SC-6: the column mapping for an Excel/CSV file. The sheet picker starts on the first sheet
 * (the template's second "How to fill" sheet is never preselected); the headings toggle, the four
 * column pickers and the 5-row preview all come from the first response — nothing is saved until
 * Continue. */
export function MappingStage({ draft, busy, error, onContinue, onBack }: Props) {
  const [sheet, setSheet] = useState(
    draft.sheets.includes(draft.sheet) ? draft.sheet : draft.sheets[0],
  );
  const view = draft.sheet_previews?.[sheet] ?? {
    header_row: draft.header_row,
    guessed_mapping: draft.guessed_mapping,
    preview: draft.preview,
  };
  const [chosen, setChosen] = useState<Chosen>(() => fromGuess(view.guessed_mapping));
  const [headerOn, setHeaderOn] = useState(() => {
    const quantityCol = view.guessed_mapping.quantity;
    return quantityCol === undefined || !looksNumeric(view.preview[0]?.[quantityCol]);
  });
  const [editing, setEditing] = useState(!draft.mapping_confident);

  const width = Math.max(1, ...view.preview.map((row) => row.length));
  const options = useMemo(
    () =>
      Array.from({ length: width }, (_, index) => {
        const heading = headerOn ? view.preview[0]?.[index] : '';
        return { value: index, label: heading?.trim() || s.column(columnLetter(index)) };
      }),
    [width, headerOn, view.preview],
  );
  const missing = chosen.name === null || chosen.quantity === null;

  function pickSheet(name: string) {
    setSheet(name);
    const next = draft.sheet_previews?.[name];
    if (next) {
      setChosen(fromGuess(next.guessed_mapping));
      const quantityCol = next.guessed_mapping.quantity;
      setHeaderOn(quantityCol === undefined || !looksNumeric(next.preview[0]?.[quantityCol]));
    }
  }

  function submit() {
    if (chosen.name === null || chosen.quantity === null) return;
    const columns: MappingColumns = { name: chosen.name, quantity: chosen.quantity };
    if (chosen.unit !== null) columns.unit = chosen.unit;
    if (chosen.category !== null) columns.category = chosen.category;
    onContinue({
      sheet,
      header_row: headerOn ? Math.max(1, view.header_row) : 0,
      columns,
    });
  }

  const labelOf = (index: number | null) =>
    index === null ? s.none : (options[index]?.label ?? s.column(columnLetter(index)));

  return (
    <View style={styles.page}>
      <Heading level={2}>{s.title}</Heading>
      <Small style={styles.muted}>{s.subtitle}</Small>

      {error ? <Banner kind="warning">{error}</Banner> : null}
      {editing && missing ? <Banner kind="warning">{s.missing}</Banner> : null}

      {draft.sheets.length > 1 ? (
        <View style={styles.field}>
          <Body style={styles.bold}>{s.sheet}</Body>
          <View style={styles.chips}>
            {draft.sheets.map((name) => (
              <Button
                key={name}
                label={name}
                variant={name === sheet ? 'primary' : 'secondary'}
                onPress={() => pickSheet(name)}
              />
            ))}
          </View>
        </View>
      ) : null}

      <Toggle
        value={headerOn}
        onChange={setHeaderOn}
        title={s.headingToggle}
        helpText={s.headingHelp}
      />

      {editing ? (
        <View style={styles.card}>
          <ColumnSelect
            label={s.name}
            value={chosen.name}
            options={options}
            onChange={(value) => setChosen({ ...chosen, name: value })}
            allowNone={false}
          />
          <ColumnSelect
            label={s.quantity}
            value={chosen.quantity}
            options={options}
            onChange={(value) => setChosen({ ...chosen, quantity: value })}
            allowNone={false}
          />
          <ColumnSelect
            label={s.unit}
            value={chosen.unit}
            options={options}
            onChange={(value) => setChosen({ ...chosen, unit: value })}
            allowNone
          />
          <ColumnSelect
            label={s.category}
            value={chosen.category}
            options={options}
            onChange={(value) => setChosen({ ...chosen, category: value })}
            allowNone
          />
        </View>
      ) : (
        <View style={styles.card}>
          <Summary label={s.name} value={labelOf(chosen.name)} />
          <Summary label={s.quantity} value={labelOf(chosen.quantity)} />
          <Summary label={s.unit} value={labelOf(chosen.unit)} />
          <Summary label={s.category} value={labelOf(chosen.category)} />
        </View>
      )}

      <Body style={styles.bold}>{s.previewTitle}</Body>
      <View style={styles.table}>
        {view.preview.map((row, rowIndex) => (
          <View key={rowIndex} style={[styles.tr, rowIndex > 0 ? styles.trBorder : null]}>
            {options.map((option) => (
              <Small
                key={option.value}
                numberOfLines={1}
                style={[styles.td, headerOn && rowIndex === 0 ? styles.th : null]}
              >
                {row[option.value] ?? ''}
              </Small>
            ))}
          </View>
        ))}
      </View>

      <Button
        label={editing ? s.continue : s.looksRight}
        variant="primary"
        onPress={submit}
        disabled={missing}
        loading={busy}
      />
      {!editing ? (
        <Button label={s.change} variant="secondary" onPress={() => setEditing(true)} />
      ) : null}
      <Button label={strings.importCount.back} variant="secondary" onPress={onBack} />
    </View>
  );
}

function Summary({ label, value }: { label: string; value: string }) {
  return (
    <View style={styles.summary}>
      <Small style={styles.muted}>{label}</Small>
      <Body style={styles.bold}>{value}</Body>
    </View>
  );
}

function ColumnSelect({
  label,
  value,
  options,
  onChange,
  allowNone,
}: {
  label: string;
  value: number | null;
  options: { value: number; label: string }[];
  onChange: (value: number | null) => void;
  allowNone: boolean;
}) {
  return (
    <View style={styles.field}>
      <Body style={styles.bold}>{label}</Body>
      {React.createElement(
        'select',
        {
          'aria-label': label,
          value: value === null ? '' : String(value),
          onChange: (event: { target: { value: string } }) =>
            onChange(event.target.value === '' ? null : Number(event.target.value)),
          style: {
            minHeight: 48,
            borderRadius: radii.md,
            border: `2px solid ${colours.mint}`,
            padding: `0 ${spacing.sm}px`,
            fontFamily: fonts.body,
            fontSize: 16,
            color: colours.text,
            backgroundColor: colours.card,
          },
        },
        allowNone || value === null ? (
          <option value="">{allowNone ? s.none : s.choose}</option>
        ) : null,
        ...options.map((option) => (
          <option key={option.value} value={String(option.value)}>
            {option.label}
          </option>
        )),
      )}
    </View>
  );
}

const styles = StyleSheet.create({
  page: { gap: spacing.md },
  muted: { color: colours.muted },
  bold: { fontFamily: fonts.bodyExtraBold },
  field: { gap: spacing.xs },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  card: {
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.lg,
    padding: spacing.md,
    gap: spacing.md,
    backgroundColor: colours.card,
  },
  summary: { flexDirection: 'row', justifyContent: 'space-between', gap: spacing.sm },
  table: {
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.lg,
    overflow: 'hidden',
    backgroundColor: colours.card,
  },
  tr: { flexDirection: 'row' },
  trBorder: { borderTopWidth: 1, borderTopColor: colours.mint },
  td: { flex: 1, minWidth: 0, padding: spacing.sm },
  th: { fontFamily: fonts.bodyExtraBold, backgroundColor: colours.mint },
});
