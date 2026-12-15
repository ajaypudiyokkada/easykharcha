import React, { useCallback, useEffect, useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { ApiError } from '../api/client';
import type { DiningTable, FloorArea, TableShape } from '../api/tables';
import { useAuth } from '../auth/AuthContext';
import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Banner, Body, Button, ConfirmDialog, Heading, Sheet, Small, TextField } from '../ui';
import { MIN_TOUCH_TARGET } from '../ui/constants';

const s = strings.floorSetup;
const CELL = 76;
const MIN_CELL = 44;
const MAX_ROWS = 20;
const MAX_COLS = 12;

function reason(err: unknown, fallback: string): string {
  if (err instanceof ApiError && err.kind === 'server' && (err.status ?? 500) < 500) {
    return err.message;
  }
  return fallback;
}

type Editing =
  | { kind: 'add'; area: FloorArea; row: number; col: number }
  | { kind: 'edit'; area: FloorArea; table: DiningTable };

/** Orders & Kitchen settings: the Owner's areas and, for each, a grid with the tables in their cells.
 * Tap an empty cell to add a table, tap a table to edit or move it (to another cell or area), and
 * rename, reorder or delete areas (only when empty). */
export function FloorSetup({ businessId, enabled }: { businessId: number; enabled: boolean }) {
  const { authedFetch } = useAuth();
  const [areas, setAreas] = useState<FloorArea[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [editing, setEditing] = useState<Editing | null>(null);
  const [renaming, setRenaming] = useState<FloorArea | null>(null);
  const [newArea, setNewArea] = useState('');
  const [removing, setRemoving] = useState<{ table: DiningTable } | null>(null);
  const [deleting, setDeleting] = useState<FloorArea | null>(null);
  const [several, setSeveral] = useState<FloorArea | null>(null);
  const [info, setInfo] = useState<string | null>(null);

  const load = useCallback(() => {
    if (!enabled) return;
    authedFetch<FloorArea[]>(`/businesses/${businessId}/areas/`)
      .then((rows) => {
        setAreas(rows);
        setError(null);
      })
      .catch(() => setError(s.loadFailed));
  }, [authedFetch, businessId, enabled]);

  useEffect(() => {
    load();
  }, [load]);

  async function run(call: () => Promise<unknown>): Promise<string | null> {
    try {
      await call();
      load();
      return null;
    } catch (err) {
      return reason(err, s.saveFailed);
    }
  }

  const base = `/businesses/${businessId}`;
  const addArea = async () => {
    const failed = await run(() =>
      authedFetch(`${base}/areas/`, { method: 'POST', body: { name: newArea } }),
    );
    if (failed) setError(failed);
    else {
      setNewArea('');
      setError(null);
    }
  };

  return (
    <View style={[styles.wrap, enabled ? null : styles.dim]}>
      <Heading level={3}>{s.heading}</Heading>
      <Small style={styles.muted}>{s.intro}</Small>
      {error ? <Banner kind="error">{error}</Banner> : null}
      {info ? <Banner kind="success">{info}</Banner> : null}

      {(areas ?? []).map((area, index) => (
        <AreaGrid
          key={area.id}
          area={area}
          first={index === 0}
          last={index === (areas?.length ?? 1) - 1}
          onCell={(row, col) => setEditing({ kind: 'add', area, row, col })}
          onTable={(table) => setEditing({ kind: 'edit', area, table })}
          onRename={() => setRenaming(area)}
          onSeveral={() => setSeveral(area)}
          onMove={(move) =>
            void run(() =>
              authedFetch(`${base}/areas/${area.id}/`, { method: 'PATCH', body: { move } }),
            )
          }
          onDelete={() => setDeleting(area)}
        />
      ))}

      <View style={styles.addArea}>
        <TextField
          label={s.areaName}
          value={newArea}
          onChangeText={(text) => setNewArea(text.slice(0, 30))}
          placeholder={s.areaPlaceholder}
          maxLength={30}
        />
        <Button label={s.addArea} variant="outline" onPress={addArea} disabled={!enabled} />
      </View>

      <TableSheet
        editing={editing}
        areas={areas ?? []}
        onClose={() => setEditing(null)}
        onSave={async (body, tableId) => {
          const failed = await run(() =>
            tableId
              ? authedFetch(`${base}/tables/${tableId}/`, { method: 'PATCH', body })
              : authedFetch(`${base}/tables/`, { method: 'POST', body }),
          );
          if (!failed) setEditing(null);
          return failed;
        }}
        onRemove={(table) => {
          setEditing(null);
          setRemoving({ table });
        }}
      />

      <SeveralSheet
        area={several}
        onClose={() => setSeveral(null)}
        onSave={async (body) => {
          setInfo(null);
          try {
            const res = await authedFetch<{ added: number; skipped: number }>(`${base}/tables/`, {
              method: 'POST',
              body: { ...body, area: several!.id },
            });
            setInfo(strings.ordersKitchen.tables.addedSummary(res.added, res.skipped));
            setSeveral(null);
            load();
            return null;
          } catch (err) {
            return reason(err, s.saveFailed);
          }
        }}
      />

      <RenameSheet
        area={renaming}
        onClose={() => setRenaming(null)}
        onSave={async (name) => {
          const failed = await run(() =>
            authedFetch(`${base}/areas/${renaming!.id}/`, { method: 'PATCH', body: { name } }),
          );
          if (!failed) setRenaming(null);
          return failed;
        }}
      />

      <ConfirmDialog
        visible={removing !== null}
        title={removing ? strings.ordersKitchen.tables.removeTitle(removing.table.name) : ''}
        body={strings.ordersKitchen.tables.removeBody}
        confirmLabel={strings.ordersKitchen.tables.removeYes}
        cancelLabel={strings.ordersKitchen.tables.removeNo}
        onCancel={() => setRemoving(null)}
        onConfirm={async () => {
          const target = removing;
          setRemoving(null);
          if (!target) return;
          const failed = await run(() =>
            authedFetch(`${base}/tables/${target.table.id}/`, {
              method: 'PATCH',
              body: { is_active: false },
            }),
          );
          if (failed) setError(failed);
        }}
      />

      <ConfirmDialog
        visible={deleting !== null}
        title={deleting ? `${s.deleteArea}: ${deleting.name}?` : ''}
        body={deleting && deleting.tables.length > 0 ? s.deleteBlocked : ''}
        confirmLabel={s.deleteArea}
        cancelLabel={strings.ordersKitchen.tables.removeNo}
        onCancel={() => setDeleting(null)}
        onConfirm={async () => {
          const target = deleting;
          setDeleting(null);
          if (!target) return;
          const failed = await run(() =>
            authedFetch(`${base}/areas/${target.id}/`, { method: 'DELETE' }),
          );
          if (failed) setError(failed);
        }}
      />
    </View>
  );
}

function AreaGrid({
  area,
  first,
  last,
  onCell,
  onTable,
  onRename,
  onSeveral,
  onMove,
  onDelete,
}: {
  area: FloorArea;
  first: boolean;
  last: boolean;
  onCell: (row: number, col: number) => void;
  onTable: (table: DiningTable) => void;
  onRename: () => void;
  onSeveral: () => void;
  onMove: (move: 'up' | 'down') => void;
  onDelete: () => void;
}) {
  const maxRow = Math.max(-1, ...area.tables.map((t) => t.row ?? 0));
  const maxCol = Math.max(-1, ...area.tables.map((t) => t.col ?? 0));
  const [width, setWidth] = useState(0);
  const rows = Math.min(MAX_ROWS, Math.max(2, maxRow + 2));
  const wantCols = Math.min(MAX_COLS, Math.max(4, maxCol + 2));
  const at = new Map(area.tables.map((t) => [`${t.row ?? 0}:${t.col ?? 0}`, t]));
  // Cells shrink to fit the screen (never narrower than a touch target) and a row that still cannot
  // fit wraps onto the next line, so the grid never scrolls sideways.
  const fit = width > 0 ? Math.floor(width / (MIN_CELL + 6)) : wantCols;
  // Spare empty columns are dropped when there is no room for them; the tables' own columns stay.
  const cols = Math.max(maxCol + 1, Math.min(wantCols, fit));
  const cell = width > 0 ? Math.max(MIN_CELL, Math.min(CELL, Math.floor(width / cols) - 6)) : CELL;
  return (
    <View style={styles.area}>
      <View style={styles.areaHead}>
        <Body style={styles.areaName}>{area.name}</Body>
        <Link label={s.rename} onPress={onRename} />
        <Link label={s.addSeveral} onPress={onSeveral} />
        {first ? null : <Link label={s.moveUp} onPress={() => onMove('up')} />}
        {last ? null : <Link label={s.moveDown} onPress={() => onMove('down')} />}
        {area.tables.length === 0 ? <Link label={s.deleteArea} onPress={onDelete} /> : null}
      </View>
      <View onLayout={(e) => setWidth(Math.floor(e.nativeEvent.layout.width))}>
        {Array.from({ length: rows }, (_, r) => (
          <View key={r} style={styles.gridRow}>
            {Array.from({ length: cols }, (_, c) => {
              const table = at.get(`${r}:${c}`);
              const size = { width: cell, height: cell };
              return table ? (
                <Pressable
                  key={c}
                  accessibilityRole="button"
                  accessibilityLabel={`${s.editTable}: ${table.name}`}
                  onPress={() => onTable(table)}
                  style={[
                    styles.cell,
                    size,
                    styles.table,
                    cell < 60 ? styles.cellSmall : null,
                    table.shape === 'round' ? { borderRadius: cell / 2 } : null,
                  ]}
                >
                  <Body style={styles.tableName} numberOfLines={2}>
                    {table.name}
                  </Body>
                  {table.seats && cell >= 64 ? (
                    <Small style={styles.muted}>{s.seatsText(table.seats)}</Small>
                  ) : null}
                </Pressable>
              ) : (
                <Pressable
                  key={c}
                  accessibilityRole="button"
                  accessibilityLabel={s.emptyCell(r + 1, c + 1)}
                  onPress={() => onCell(r, c)}
                  style={[styles.cell, size, styles.empty]}
                >
                  <Body style={styles.plus}>+</Body>
                </Pressable>
              );
            })}
          </View>
        ))}
      </View>
    </View>
  );
}

function Link({ label, onPress }: { label: string; onPress: () => void }) {
  return (
    <Pressable accessibilityRole="button" onPress={onPress} style={styles.link}>
      <Small style={styles.linkText}>{label}</Small>
    </Pressable>
  );
}

const SEAT_CHOICES = ['2', '4', '6', '8', '10'];

/** Seats as choice chips (2 / 4 / 6 / 8 / 10) plus "Other" with a number box. A value that is not
 * one of the chips (an older table with 12 seats, say) opens on "Other". Tapping the chosen chip
 * again clears it, since seats are optional. */
function SeatsPicker({ value, onChange }: { value: string; onChange: (next: string) => void }) {
  const [otherOpen, setOtherOpen] = useState(value !== '' && !SEAT_CHOICES.includes(value));
  const other = otherOpen || (value !== '' && !SEAT_CHOICES.includes(value));
  return (
    <View style={styles.gap}>
      <Small style={styles.muted}>{s.seats}</Small>
      <View style={styles.chips}>
        {SEAT_CHOICES.map((choice) => {
          const on = !other && value === choice;
          return (
            <Pressable
              key={choice}
              accessibilityRole="button"
              accessibilityLabel={s.seatsText(Number(choice))}
              accessibilityState={{ selected: on }}
              onPress={() => {
                setOtherOpen(false);
                onChange(on ? '' : choice);
              }}
              style={[styles.chip, on ? styles.chipOn : null]}
            >
              <Small style={styles.chipText}>{choice}</Small>
            </Pressable>
          );
        })}
        <Pressable
          accessibilityRole="button"
          accessibilityState={{ selected: other }}
          onPress={() => {
            setOtherOpen(true);
            if (SEAT_CHOICES.includes(value)) onChange('');
          }}
          style={[styles.chip, other ? styles.chipOn : null]}
        >
          <Small style={styles.chipText}>{s.seatsOther}</Small>
        </Pressable>
      </View>
      {other ? (
        <TextField
          label={s.seatsOtherLabel}
          value={value}
          onChangeText={(t) => onChange(t.replace(/[^0-9]/g, '').slice(0, 2))}
          keyboardType="number-pad"
        />
      ) : null}
    </View>
  );
}

/** "Add several tables" for one area: a name pattern, a from-to range and seats. They fill the next
 * free cells of that area. */
function SeveralSheet({
  area,
  onClose,
  onSave,
}: {
  area: FloorArea | null;
  onClose: () => void;
  onSave: (body: Record<string, unknown>) => Promise<string | null>;
}) {
  const [prefix, setPrefix] = useState('T');
  const [first, setFirst] = useState('1');
  const [last, setLast] = useState('6');
  const [seats, setSeats] = useState('');
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    if (!area) return;
    setPrefix('T');
    setFirst('1');
    setLast('6');
    setSeats('');
    setError(null);
  }, [area]);
  const from = Number(first);
  const to = Number(last);
  const valid = first !== '' && last !== '' && to >= from;
  async function save() {
    if (!valid) {
      setError(s.rangeInvalid);
      return;
    }
    setError(
      await onSave({
        prefix,
        start: from,
        end: to,
        ...(seats.trim() === '' ? {} : { seats: Number(seats) }),
      }),
    );
  }
  return (
    <Sheet visible={area !== null} onClose={onClose} title={s.addSeveral}>
      <View style={styles.gap}>
        <TextField
          label={s.prefix}
          value={prefix}
          onChangeText={(t) => setPrefix(t.slice(0, 24))}
        />
        <TextField
          label={s.from}
          value={first}
          onChangeText={(t) => setFirst(t.replace(/[^0-9]/g, '').slice(0, 3))}
          keyboardType="number-pad"
        />
        <TextField
          label={s.to}
          value={last}
          onChangeText={(t) => setLast(t.replace(/[^0-9]/g, '').slice(0, 3))}
          keyboardType="number-pad"
        />
        <SeatsPicker key={area?.id ?? 0} value={seats} onChange={setSeats} />
        {valid ? (
          <Small style={styles.muted}>{s.preview(`${prefix}${from}`, `${prefix}${to}`)}</Small>
        ) : null}
        {error ? <Banner kind="error">{error}</Banner> : null}
        <Button label={s.addTablesAction} variant="primary" onPress={save} />
      </View>
    </Sheet>
  );
}

function RenameSheet({
  area,
  onClose,
  onSave,
}: {
  area: FloorArea | null;
  onClose: () => void;
  onSave: (name: string) => Promise<string | null>;
}) {
  const [name, setName] = useState('');
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    setName(area?.name ?? '');
    setError(null);
  }, [area]);
  return (
    <Sheet visible={area !== null} onClose={onClose} title={s.rename}>
      <View style={styles.gap}>
        <TextField label={s.areaName} value={name} onChangeText={setName} maxLength={30} />
        {error ? <Banner kind="error">{error}</Banner> : null}
        <Button
          label={s.save}
          variant="primary"
          onPress={async () => setError(await onSave(name))}
        />
      </View>
    </Sheet>
  );
}

function Stepper({
  label,
  value,
  onChange,
  max,
}: {
  label: string;
  value: number;
  onChange: (next: number) => void;
  max: number;
}) {
  return (
    <View style={styles.stepper}>
      <Small style={styles.muted}>{label}</Small>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={`${label} −`}
        onPress={() => onChange(Math.max(1, value - 1))}
        style={styles.stepBtn}
      >
        <Body>−</Body>
      </Pressable>
      <Body style={styles.stepValue}>{value}</Body>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={`${label} +`}
        onPress={() => onChange(Math.min(max, value + 1))}
        style={styles.stepBtn}
      >
        <Body>+</Body>
      </Pressable>
    </View>
  );
}

function TableSheet({
  editing,
  areas,
  onClose,
  onSave,
  onRemove,
}: {
  editing: Editing | null;
  areas: FloorArea[];
  onClose: () => void;
  onSave: (body: Record<string, unknown>, tableId?: number) => Promise<string | null>;
  onRemove: (table: DiningTable) => void;
}) {
  const [name, setName] = useState('');
  const [seats, setSeats] = useState('');
  const [shape, setShape] = useState<TableShape>('square');
  const [areaId, setAreaId] = useState<number | null>(null);
  const [row, setRow] = useState(1);
  const [col, setCol] = useState(1);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    if (!editing) return;
    setError(null);
    if (editing.kind === 'add') {
      setName('');
      setSeats('');
      setShape('square');
      setAreaId(editing.area.id);
      setRow(editing.row + 1);
      setCol(editing.col + 1);
    } else {
      const t = editing.table;
      setName(t.name);
      setSeats(t.seats ? String(t.seats) : '');
      setShape(t.shape ?? 'square');
      setAreaId(editing.area.id);
      setRow((t.row ?? 0) + 1);
      setCol((t.col ?? 0) + 1);
    }
  }, [editing]);

  async function save() {
    if (!name.trim()) {
      setError(s.nameRequired);
      return;
    }
    const body = {
      name: name.trim(),
      seats: seats.trim() === '' ? null : Number(seats),
      shape,
      area: areaId,
      row: row - 1,
      col: col - 1,
    };
    setError(await onSave(body, editing?.kind === 'edit' ? editing.table.id : undefined));
  }

  return (
    <Sheet
      visible={editing !== null}
      onClose={onClose}
      title={editing?.kind === 'edit' ? s.editTable : s.addTable}
    >
      <View style={styles.gap}>
        <TextField label={s.tableName} value={name} onChangeText={setName} maxLength={30} />
        <SeatsPicker
          key={editing?.kind === 'edit' ? `t${editing.table.id}` : 'new'}
          value={seats}
          onChange={setSeats}
        />
        <Small style={styles.muted}>{s.shape}</Small>
        <View style={styles.chips}>
          {(['square', 'round'] as const).map((value) => (
            <Pressable
              key={value}
              accessibilityRole="radio"
              accessibilityState={{ checked: shape === value }}
              onPress={() => setShape(value)}
              style={[styles.chip, shape === value ? styles.chipOn : null]}
            >
              <Small style={styles.chipText}>{s.shapes[value]}</Small>
            </Pressable>
          ))}
        </View>
        <Small style={styles.muted}>{s.moveHint}</Small>
        {areas.length > 1 ? (
          <View style={styles.chips}>
            {areas.map((a) => (
              <Pressable
                key={a.id}
                accessibilityRole="radio"
                accessibilityState={{ checked: areaId === a.id }}
                onPress={() => setAreaId(a.id)}
                style={[styles.chip, areaId === a.id ? styles.chipOn : null]}
              >
                <Small style={styles.chipText}>{a.name}</Small>
              </Pressable>
            ))}
          </View>
        ) : null}
        <Stepper label={s.row} value={row} onChange={setRow} max={20} />
        <Stepper label={s.col} value={col} onChange={setCol} max={12} />
        {error ? <Banner kind="error">{error}</Banner> : null}
        <Button label={s.save} variant="primary" onPress={save} />
        {editing?.kind === 'edit' ? (
          <Button label={s.removeTable} variant="danger" onPress={() => onRemove(editing.table)} />
        ) : null}
      </View>
    </Sheet>
  );
}

const styles = StyleSheet.create({
  wrap: { gap: spacing.md },
  dim: { opacity: 0.5 },
  gap: { gap: spacing.sm },
  muted: { color: colours.muted },
  area: { gap: spacing.sm },
  areaHead: { flexDirection: 'row', alignItems: 'center', gap: spacing.md, flexWrap: 'wrap' },
  areaName: { fontFamily: fonts.bodyExtraBold },
  link: { minHeight: 32, justifyContent: 'center' },
  linkText: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  gridRow: { flexDirection: 'row', flexWrap: 'wrap' },
  cell: {
    width: CELL,
    height: CELL,
    margin: 3,
    alignItems: 'center',
    justifyContent: 'center',
    borderRadius: radii.md,
  },
  table: {
    borderWidth: 2,
    borderColor: colours.primary,
    backgroundColor: colours.mint,
    padding: 4,
  },
  round: { borderRadius: CELL / 2 },
  tableName: { fontFamily: fonts.bodyExtraBold, fontSize: 12, lineHeight: 14, textAlign: 'center' },
  // A small cell has less room: tighter corners so the name is never clipped by them.
  cellSmall: { borderRadius: 10, padding: 0 },
  empty: { borderWidth: 2, borderColor: colours.mint, borderStyle: 'dashed' },
  plus: { color: colours.muted, fontSize: 22 },
  addArea: { gap: spacing.sm },
  chips: { flexDirection: 'row', flexWrap: 'wrap', gap: spacing.sm },
  chip: {
    minHeight: MIN_TOUCH_TARGET,
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.pill,
    backgroundColor: colours.card,
  },
  chipOn: { borderColor: colours.primary, backgroundColor: colours.mint },
  chipText: { fontFamily: fonts.bodyExtraBold },
  stepper: { flexDirection: 'row', alignItems: 'center', gap: spacing.md },
  stepBtn: {
    width: MIN_TOUCH_TARGET,
    height: MIN_TOUCH_TARGET,
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.pill,
  },
  stepValue: { fontFamily: fonts.bodyExtraBold, minWidth: 28, textAlign: 'center' },
});
