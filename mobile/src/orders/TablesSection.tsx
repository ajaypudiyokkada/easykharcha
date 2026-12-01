import React, { useCallback, useEffect, useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import { ApiError } from '../api/client';
import type { AddTablesResult, DiningTable } from '../api/tables';
import { useAuth } from '../auth/AuthContext';
import { strings } from '../strings';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { Banner, Body, Button, ConfirmDialog, Heading, Sheet, Small, TextField } from '../ui';
import { MIN_TOUCH_TARGET } from '../ui/constants';

const s = strings.ordersKitchen.tables;
const DEFAULT_PREFIX = 'Table';
const MAX_NAME = 30;

/** The server's own reason for a refused request (a name already used, too many tables), shown as is. */
function reason(err: unknown, fallback: string): string {
  if (err instanceof ApiError && err.kind === 'server' && (err.status ?? 500) < 500) {
    return err.message;
  }
  return fallback;
}

/** Orders & Kitchen settings: the Owner's tables. `enabled` is the SAVED Kitchen tokens switch (the
 * server refuses table calls while it is off), so the section is greyed until it is saved on. */
export function TablesSection({ businessId, enabled }: { businessId: number; enabled: boolean }) {
  const { authedFetch } = useAuth();
  const [tables, setTables] = useState<DiningTable[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [addOpen, setAddOpen] = useState(false);
  const [editing, setEditing] = useState<DiningTable | null>(null);
  const [removing, setRemoving] = useState<DiningTable | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(() => {
    if (!enabled) return;
    authedFetch<DiningTable[]>(`/businesses/${businessId}/tables/`)
      .then((rows) => {
        setTables(rows);
        setError(null);
      })
      .catch(() => setError(s.loadFailed));
  }, [authedFetch, businessId, enabled]);

  useEffect(() => {
    load();
  }, [load]);

  async function rename(table: DiningTable, name: string): Promise<string | null> {
    try {
      const updated = await authedFetch<DiningTable>(
        `/businesses/${businessId}/tables/${table.id}/`,
        { method: 'PATCH', body: { name } },
      );
      setTables((rows) => rows?.map((r) => (r.id === updated.id ? updated : r)) ?? rows);
      setInfo(null);
      return null;
    } catch (err) {
      return reason(err, s.saveFailed);
    }
  }

  async function remove() {
    if (!removing) return;
    setBusy(true);
    try {
      await authedFetch(`/businesses/${businessId}/tables/${removing.id}/`, {
        method: 'PATCH',
        body: { is_active: false },
      });
      setTables((rows) => rows?.filter((r) => r.id !== removing.id) ?? rows);
      setRemoving(null);
    } catch (err) {
      setRemoving(null);
      setError(reason(err, s.saveFailed));
    } finally {
      setBusy(false);
    }
  }

  return (
    <View style={[styles.section, enabled ? null : styles.dimmed]}>
      <Heading level={3}>{s.heading}</Heading>
      <Small style={styles.muted}>{s.intro}</Small>
      {!enabled ? <Small style={styles.muted}>{strings.ordersKitchen.dependsNote}</Small> : null}
      {error ? <Banner kind="error">{error}</Banner> : null}
      {info ? <Banner kind="success">{info}</Banner> : null}

      {enabled && tables !== null && tables.length === 0 ? (
        <Small style={styles.muted}>{s.empty}</Small>
      ) : null}
      {enabled
        ? tables?.map((table) => (
            <View key={table.id} style={styles.row}>
              <Body style={styles.name} numberOfLines={1}>
                {table.name}
              </Body>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={`${s.rename} ${table.name}`}
                onPress={() => setEditing(table)}
                style={styles.linkBtn}
              >
                <Small style={styles.linkText}>{s.rename}</Small>
              </Pressable>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={`${s.remove} ${table.name}`}
                onPress={() => setRemoving(table)}
                style={styles.linkBtn}
              >
                <Small style={styles.removeText}>{s.remove}</Small>
              </Pressable>
            </View>
          ))
        : null}
      <Button
        label={s.add}
        variant="secondary"
        onPress={() => setAddOpen(true)}
        disabled={!enabled}
      />

      <AddTablesSheet
        visible={addOpen}
        onClose={() => setAddOpen(false)}
        businessId={businessId}
        onAdded={(result) => {
          setTables(result.tables);
          setInfo(s.addedSummary(result.added, result.skipped));
          setAddOpen(false);
        }}
      />
      <RenameSheet
        table={editing}
        onClose={() => setEditing(null)}
        onSave={async (name) => {
          if (!editing) return null;
          const problem = await rename(editing, name);
          if (!problem) setEditing(null);
          return problem;
        }}
      />
      <ConfirmDialog
        visible={removing !== null}
        title={removing ? s.removeTitle(removing.name) : ''}
        body={s.removeBody}
        confirmLabel={s.removeYes}
        cancelLabel={s.removeNo}
        onConfirm={remove}
        onCancel={() => setRemoving(null)}
        confirmLoading={busy}
      />
    </View>
  );
}

function RenameSheet({
  table,
  onClose,
  onSave,
}: {
  table: DiningTable | null;
  onClose: () => void;
  onSave: (name: string) => Promise<string | null>;
}) {
  const [name, setName] = useState('');
  const [problem, setProblem] = useState<string | undefined>();
  const [saving, setSaving] = useState(false);
  useEffect(() => {
    setName(table?.name ?? '');
    setProblem(undefined);
  }, [table]);
  return (
    <Sheet visible={table !== null} onClose={onClose} title={s.renameTitle}>
      <View style={styles.sheetBody}>
        <TextField
          label={s.nameLabel}
          value={name}
          onChangeText={(v) => {
            setName(v.slice(0, MAX_NAME));
            setProblem(undefined);
          }}
          maxLength={MAX_NAME}
          error={problem}
        />
        <Button
          label={s.save}
          variant="primary"
          loading={saving}
          onPress={async () => {
            if (!name.trim()) {
              setProblem(s.nameRequired);
              return;
            }
            setSaving(true);
            setProblem((await onSave(name.trim())) ?? undefined);
            setSaving(false);
          }}
        />
      </View>
    </Sheet>
  );
}

function AddTablesSheet({
  visible,
  onClose,
  businessId,
  onAdded,
}: {
  visible: boolean;
  onClose: () => void;
  businessId: number;
  onAdded: (result: AddTablesResult) => void;
}) {
  const { authedFetch } = useAuth();
  const [tab, setTab] = useState<'many' | 'one'>('many');
  const [prefix, setPrefix] = useState(DEFAULT_PREFIX);
  const [count, setCount] = useState('');
  const [name, setName] = useState('');
  const [problem, setProblem] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!visible) return;
    setTab('many');
    setPrefix(DEFAULT_PREFIX);
    setCount('');
    setName('');
    setProblem(null);
  }, [visible]);

  const n = Number(count);
  const countOk = /^\d+$/.test(count) && n >= 1 && n <= 100;
  const cleanPrefix = prefix.trim() || DEFAULT_PREFIX;
  const preview = countOk ? s.preview(cleanPrefix, n) : '';

  async function submit() {
    setProblem(null);
    if (tab === 'many' && !countOk) {
      setProblem(s.countInvalid);
      return;
    }
    if (tab === 'one' && !name.trim()) {
      setProblem(s.nameRequired);
      return;
    }
    setSaving(true);
    try {
      const result = await authedFetch<AddTablesResult>(`/businesses/${businessId}/tables/`, {
        method: 'POST',
        body: tab === 'many' ? { prefix: cleanPrefix, count: n } : { name: name.trim() },
      });
      onAdded(result);
    } catch (err) {
      setProblem(reason(err, s.saveFailed));
    } finally {
      setSaving(false);
    }
  }

  return (
    <Sheet visible={visible} onClose={onClose} title={s.add}>
      <View style={styles.sheetBody}>
        <View style={styles.tabs}>
          {(['many', 'one'] as const).map((key) => (
            <Pressable
              key={key}
              accessibilityRole="button"
              onPress={() => {
                setTab(key);
                setProblem(null);
              }}
              style={[styles.tab, tab === key ? styles.tabOn : null]}
            >
              <Small style={[styles.tabText, tab === key ? styles.tabTextOn : null]}>
                {key === 'many' ? s.tabMany : s.tabOne}
              </Small>
            </Pressable>
          ))}
        </View>
        {tab === 'many' ? (
          <>
            <TextField
              label={s.prefixLabel}
              value={prefix}
              onChangeText={(v) => setPrefix(v.slice(0, 24))}
              maxLength={24}
            />
            <TextField
              label={s.countLabel}
              value={count}
              onChangeText={(v) => setCount(v.replace(/[^0-9]/g, '').slice(0, 3))}
              keyboardType="number-pad"
              maxLength={3}
            />
            {preview ? <Small style={styles.muted}>{preview}</Small> : null}
          </>
        ) : (
          <TextField
            label={s.nameLabel}
            value={name}
            onChangeText={(v) => setName(v.slice(0, MAX_NAME))}
            placeholder={s.namePlaceholder}
            maxLength={MAX_NAME}
          />
        )}
        {problem ? <Banner kind="error">{problem}</Banner> : null}
        <Button label={s.addAction} variant="primary" loading={saving} onPress={submit} />
      </View>
    </Sheet>
  );
}

const styles = StyleSheet.create({
  section: { gap: spacing.sm },
  dimmed: { opacity: 0.5 },
  muted: { color: colours.muted },
  row: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    minHeight: 52,
    paddingLeft: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    backgroundColor: colours.card,
  },
  name: { flex: 1, fontFamily: fonts.bodyExtraBold },
  linkBtn: { minHeight: MIN_TOUCH_TARGET, minWidth: MIN_TOUCH_TARGET, justifyContent: 'center' },
  linkText: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  removeText: { color: colours.danger, fontFamily: fonts.bodyExtraBold },
  sheetBody: { gap: spacing.md },
  tabs: { flexDirection: 'row', gap: spacing.sm },
  tab: {
    minHeight: MIN_TOUCH_TARGET,
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
    borderRadius: radii.pill,
    borderWidth: 2,
    borderColor: colours.mint,
  },
  tabOn: { backgroundColor: colours.primary, borderColor: colours.primary },
  tabText: { fontFamily: fonts.bodyExtraBold, color: colours.text },
  tabTextOn: { color: colours.card },
});
