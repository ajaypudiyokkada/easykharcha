import { Redirect, useRouter } from 'expo-router';
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, View } from 'react-native';

import type {
  SizeGroup,
  SizeGroups,
  SizeLine,
  SizeMember,
  SizeSuggestion,
} from '../../src/api/recipes';
import type { StockItem } from '../../src/api/stock';
import { useAuth } from '../../src/auth/AuthContext';
import { can } from '../../src/auth/permissions';
import { shownAmount, startAmount, stepFor } from '../../src/recipes/cardMath';
import { strings } from '../../src/strings';
import { colours, fonts, radii, spacing } from '../../src/theme/tokens';
import {
  AppShell,
  Banner,
  Body,
  Button,
  Heading,
  NoAccess,
  ReadError,
  Screen,
  Sheet,
  Small,
  TextField,
} from '../../src/ui';
import { HOME_CONTENT_WIDTH, MIN_TOUCH_TARGET } from '../../src/ui/constants';

const s = strings.recipes.sizes;

type Row = { stock_item: number; name: string; unit: string; amount: number; hidden: boolean };

const rowsOf = (member: SizeMember, stockById: Map<number, StockItem>): Row[] =>
  member.ingredients.map((line: SizeLine) => ({
    stock_item: line.stock_item,
    name: line.name,
    unit: line.unit,
    amount: Number(line.quantity),
    hidden: !!stockById.get(line.stock_item)?.is_consumable || line.is_consumable,
  }));

/** R4 "Sizes from one dish": the owner sets one size; EK works the other sizes out and keeps them in
 * step, unless a size is set by hand. */
export default function SizesScreen() {
  const router = useRouter();
  const { status, user, businesses, authedFetch } = useAuth();
  const business = businesses[0];

  const [data, setData] = useState<SizeGroups | null>(null);
  const [stock, setStock] = useState<StockItem[]>([]);
  const [failed, setFailed] = useState(false);
  const [dismissed, setDismissed] = useState<Set<string>>(new Set());
  const [toast, setToast] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  // Each group editor hands over its save, so one sticky button saves every group on the screen.
  const savers = useRef(new Map<number, () => Promise<boolean>>());

  async function saveEverything() {
    setSaving(true);
    let ok = true;
    for (const save of savers.current.values()) ok = (await save()) && ok;
    setSaving(false);
    if (ok) {
      setToast(s.saved);
      load();
    }
  }

  const load = useCallback(() => {
    if (!business) return;
    setFailed(false);
    Promise.all([
      authedFetch<SizeGroups>(`/businesses/${business.id}/sell-items/size-groups/`),
      authedFetch<StockItem[]>(`/businesses/${business.id}/stock-items/`),
    ])
      .then(([groups, items]) => {
        setData(groups);
        setStock(items);
      })
      .catch(() => setFailed(true));
  }, [business, authedFetch]);

  useEffect(load, [load]);

  if (status === 'bootstrapping') {
    return (
      <View style={styles.loading}>
        <ActivityIndicator color={colours.primary} />
      </View>
    );
  }
  if (status === 'signedOut' || !user) return <Redirect href="/login" />;
  if (!business) return <Redirect href="/home" />;
  if (!can(business.permissions ?? [], 'sellitems.manage')) {
    return (
      <AppShell active="settings">
        <Screen maxWidth={HOME_CONTENT_WIDTH}>
          <NoAccess />
        </Screen>
      </AppShell>
    );
  }

  async function link(suggestion: SizeSuggestion) {
    const base = suggestion.members.find((m) => m.is_base) ?? suggestion.members[0];
    try {
      await authedFetch(`/businesses/${business!.id}/sell-items/size-groups/`, {
        method: 'POST',
        body: {
          name: suggestion.name,
          unit_word: suggestion.unit_word,
          base: base.sell_item,
          members: suggestion.members.map((m) => ({
            sell_item: m.sell_item,
            factor: m.factor,
            count: m.count,
          })),
        },
      });
      load();
    } catch {
      setToast(strings.recipes.card.saveFailed);
    }
  }

  const suggestions = (data?.suggestions ?? []).filter((x) => !dismissed.has(x.name));

  return (
    <AppShell active="settings">
      <Screen
        maxWidth={HOME_CONTENT_WIDTH}
        bottomBar={
          data && data.groups.length > 0 ? (
            <View>
              <Button
                label={s.saveAll(data.groups.reduce((n, g) => n + g.members.length, 0))}
                onPress={() => void saveEverything()}
                loading={saving}
              />
            </View>
          ) : undefined
        }
      >
        <Heading level={1}>{s.title}</Heading>
        <Body style={styles.muted}>{s.hint}</Body>
        {toast ? <Banner kind="success">{toast}</Banner> : null}
        {failed ? (
          <ReadError onRetry={load} loading={false} />
        ) : data === null ? (
          <ActivityIndicator color={colours.primary} />
        ) : (
          <>
            {suggestions.map((suggestion) => (
              <View key={suggestion.name} style={styles.box}>
                <Body style={styles.bold}>{s.suggestionTitle(suggestion.name)}</Body>
                <Small style={styles.muted}>
                  {suggestion.members.map((m) => m.name).join(' · ')}
                </Small>
                <View style={styles.pair}>
                  <View style={styles.half}>
                    <Button
                      label={s.notNow}
                      variant="secondary"
                      onPress={() => setDismissed((d) => new Set(d).add(suggestion.name))}
                    />
                  </View>
                  <View style={styles.half}>
                    <Button label={s.link} onPress={() => void link(suggestion)} />
                  </View>
                </View>
              </View>
            ))}
            {data.groups.map((group) => (
              <GroupEditor
                key={group.id}
                group={group}
                stock={stock}
                register={(save) => {
                  if (save) savers.current.set(group.id, save);
                  else savers.current.delete(group.id);
                }}
                onUnlinked={load}
              />
            ))}
            {data.groups.length === 0 && suggestions.length === 0 ? (
              <Body style={styles.muted}>{s.none}</Body>
            ) : null}
            <Pressable
              accessibilityRole="link"
              onPress={() => router.replace('/settings/sell')}
              style={styles.backLink}
            >
              <Small style={styles.linkText}>{s.backToDishes}</Small>
            </Pressable>
          </>
        )}
      </Screen>
    </AppShell>
  );
}

function GroupEditor({
  group,
  stock,
  register,
  onUnlinked,
}: {
  group: SizeGroup;
  stock: StockItem[];
  register: (save: (() => Promise<boolean>) | null) => void;
  onUnlinked: () => void;
}) {
  const { businesses, authedFetch } = useAuth();
  const business = businesses[0];
  const stockById = useMemo(() => new Map(stock.map((item) => [item.id, item])), [stock]);
  const base = group.members.find((m) => m.is_base) ?? group.members[0];
  const baseFactor = Number(base.factor);

  const [baseRows, setBaseRows] = useState<Row[]>(() => rowsOf(base, stockById));
  // Sizes edited by hand in this session (or set by hand before): their own amounts, kept as typed.
  const [handRows, setHandRows] = useState<Record<number, Row[]>>({});
  const [editing, setEditing] = useState<number | null>(null);
  const [picking, setPicking] = useState<number | null>(null);
  const [search, setSearch] = useState('');
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setBaseRows(rowsOf(base, stockById));
    setHandRows({});
    setEditing(null);
  }, [group, base, stockById]);

  const others = group.members.filter((m) => m !== base);
  const visibleBase = baseRows.filter((r) => !r.hidden);

  const autoRows = (member: SizeMember): Row[] =>
    baseRows.map((row) => ({
      ...row,
      amount: Math.round(((row.amount * Number(member.factor)) / baseFactor) * 1000) / 1000,
    }));
  const rowsFor = (member: SizeMember): Row[] =>
    handRows[member.sell_item] ?? (member.is_manual ? rowsOf(member, stockById) : autoRows(member));

  function bump(rows: Row[], index: number, direction: 1 | -1): Row[] {
    return rows.map((row, i) => {
      if (i !== index) return row;
      const item = stockById.get(row.stock_item);
      const step = item ? stepFor(item) : 10;
      return { ...row, amount: Math.max(step, row.amount + direction * step) };
    });
  }

  function addToBase(item: StockItem) {
    setBaseRows((rows) =>
      rows.some((r) => r.stock_item === item.id)
        ? rows
        : [
            ...rows,
            {
              stock_item: item.id,
              name: item.name,
              unit: item.unit,
              amount: startAmount(item),
              hidden: false,
            },
          ],
    );
    setPicking(null);
    setSearch('');
  }

  /** Saves this group's sizes; false when it could not (the reason shows in the group). */
  async function saveAll(): Promise<boolean> {
    if (!business) return false;
    if (visibleBase.length === 0) {
      setError(strings.recipes.card.needOne);
      return false;
    }
    setError(null);
    const toLines = (rows: Row[]) =>
      rows.map((r) => ({ stock_item: r.stock_item, quantity: String(r.amount), entry_unit: null }));
    try {
      await authedFetch(`/businesses/${business.id}/sell-items/size-groups/${group.id}/recipe/`, {
        method: 'POST',
        body: {
          base: toLines(baseRows),
          members: Object.entries(handRows).map(([id, rows]) => ({
            sell_item: Number(id),
            ingredients: toLines(rows),
          })),
        },
      });
      return true;
    } catch {
      setError(strings.recipes.card.saveFailed);
      return false;
    }
  }

  const saveRef = useRef(saveAll);
  saveRef.current = saveAll;
  useEffect(() => {
    register(() => saveRef.current());
    return () => register(null);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [group.id]);

  async function unlink() {
    if (!business) return;
    try {
      await authedFetch(`/businesses/${business.id}/sell-items/size-groups/${group.id}/`, {
        method: 'DELETE',
      });
      onUnlinked();
    } catch {
      setError(strings.recipes.card.saveFailed);
    }
  }

  const perUnit =
    group.unit_word && base.count && Number(base.count) > 0
      ? visibleBase
          .map(
            (r) => `${shownAmount(r.amount / Number(base.count), r.unit)} ${r.name.toLowerCase()}`,
          )
          .join(' and ')
      : '';
  const key = search.trim().toLowerCase();
  const pickList = stock.filter(
    (item) =>
      !item.is_consumable &&
      !baseRows.some((r) => r.stock_item === item.id) &&
      (!key || item.name.toLowerCase().includes(key)),
  );

  function Stepper({ rows, onChange }: { rows: Row[]; onChange: (rows: Row[]) => void }) {
    return (
      <>
        {rows.map((row, index) =>
          row.hidden ? null : (
            <View key={row.stock_item} style={styles.line}>
              <Body style={styles.lineName}>{row.name}</Body>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={`${strings.recipes.card.less} ${row.name}`}
                onPress={() => onChange(bump(rows, index, -1))}
                style={styles.stepButton}
              >
                <Heading level={3}>−</Heading>
              </Pressable>
              <Body style={styles.lineAmount}>{shownAmount(row.amount, row.unit)}</Body>
              <Pressable
                accessibilityRole="button"
                accessibilityLabel={`${strings.recipes.card.more} ${row.name}`}
                onPress={() => onChange(bump(rows, index, 1))}
                style={styles.stepButton}
              >
                <Heading level={3}>+</Heading>
              </Pressable>
            </View>
          ),
        )}
      </>
    );
  }

  return (
    <View style={styles.box}>
      <Heading level={2}>{group.name}</Heading>

      <View style={styles.sizeCard}>
        <View style={styles.sizeHead}>
          <Body style={styles.bold}>{base.name}</Body>
          <Small style={styles.tagOn}>{s.youSetThis}</Small>
        </View>
        <Stepper rows={baseRows} onChange={setBaseRows} />
        {visibleBase.length === 0 ? (
          <Small style={styles.muted}>{strings.recipes.card.noItems}</Small>
        ) : null}
        <Pressable
          accessibilityRole="button"
          onPress={() => setPicking(base.sell_item)}
          style={styles.link}
        >
          <Small style={styles.linkText}>{strings.recipes.card.somethingElse}</Small>
        </Pressable>
        {perUnit ? (
          <Small style={styles.perUnit}>{s.perUnit(perUnit, group.unit_word)}</Small>
        ) : null}
      </View>

      <Small style={styles.sectionLabel}>{s.workedOut}</Small>
      {others.map((member) => {
        const manual = member.is_manual || handRows[member.sell_item] !== undefined;
        const rows = rowsFor(member);
        const isEditing = editing === member.sell_item;
        return (
          <View key={member.sell_item} style={styles.sizeCard}>
            <View style={styles.sizeHead}>
              <Body style={styles.bold}>{member.name}</Body>
              <Small style={manual ? styles.tagManual : styles.tag}>
                {manual ? s.manual : s.auto}
              </Small>
            </View>
            {isEditing ? (
              <Stepper
                rows={rows}
                onChange={(next) =>
                  setHandRows((current) => ({ ...current, [member.sell_item]: next }))
                }
              />
            ) : (
              <Body style={styles.muted}>
                {rows
                  .filter((r) => !r.hidden)
                  .map((r) => `${r.name} ${shownAmount(r.amount, r.unit)}`)
                  .join(' · ') || '—'}
              </Body>
            )}
            <Pressable
              accessibilityRole="button"
              onPress={() => {
                setEditing(isEditing ? null : member.sell_item);
                if (!isEditing && handRows[member.sell_item] === undefined) {
                  setHandRows((current) => ({ ...current, [member.sell_item]: rows }));
                }
              }}
              style={styles.link}
            >
              <Small style={styles.linkText}>
                {isEditing ? strings.recipes.card.saveDone : s.setThisSize}
              </Small>
            </Pressable>
          </View>
        );
      })}

      {error ? <Banner kind="error">{error}</Banner> : null}
      <Pressable accessibilityRole="button" onPress={() => void unlink()} style={styles.link}>
        <Small style={styles.dangerText}>{s.unlink}</Small>
      </Pressable>

      <Sheet
        visible={picking !== null}
        onClose={() => setPicking(null)}
        title={strings.recipes.card.pickTitle}
      >
        <View style={styles.pickWrap}>
          <TextField
            label={strings.recipes.card.search}
            value={search}
            onChangeText={setSearch}
            clearable
            placeholder={strings.recipes.card.search}
          />
          {pickList.slice(0, 40).map((item) => (
            <Pressable
              key={item.id}
              accessibilityRole="button"
              onPress={() => addToBase(item)}
              style={styles.pickRow}
            >
              <Body>{item.name}</Body>
            </Pressable>
          ))}
        </View>
      </Sheet>
    </View>
  );
}

const styles = StyleSheet.create({
  loading: {
    flex: 1,
    alignItems: 'center',
    justifyContent: 'center',
    backgroundColor: colours.background,
  },
  muted: { color: colours.muted },
  bold: { fontFamily: fonts.bodyExtraBold },
  box: {
    gap: spacing.md,
    padding: spacing.lg,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.lg,
    backgroundColor: colours.card,
  },
  pair: { flexDirection: 'row', gap: spacing.md },
  half: { flex: 1 },
  sizeCard: {
    gap: spacing.sm,
    padding: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    backgroundColor: colours.background,
  },
  sizeHead: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: spacing.sm,
  },
  tag: {
    color: colours.primary,
    fontFamily: fonts.bodyExtraBold,
    paddingHorizontal: spacing.sm,
    borderRadius: radii.pill,
    backgroundColor: colours.mint,
  },
  tagOn: {
    color: colours.card,
    fontFamily: fonts.bodyExtraBold,
    paddingHorizontal: spacing.sm,
    borderRadius: radii.pill,
    backgroundColor: colours.primary,
  },
  tagManual: { color: colours.warning, fontFamily: fonts.bodyExtraBold },
  sectionLabel: { color: colours.muted, fontFamily: fonts.bodyExtraBold },
  line: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
    minHeight: MIN_TOUCH_TARGET,
  },
  lineName: { flex: 1, minWidth: 0 },
  lineAmount: { minWidth: 72, textAlign: 'center', fontFamily: fonts.bodyExtraBold },
  stepButton: {
    width: MIN_TOUCH_TARGET,
    height: MIN_TOUCH_TARGET,
    borderRadius: MIN_TOUCH_TARGET / 2,
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 2,
    borderColor: colours.primary,
    backgroundColor: colours.card,
  },
  backLink: { minHeight: MIN_TOUCH_TARGET, alignItems: 'center', justifyContent: 'center' },
  perUnit: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  link: { minHeight: MIN_TOUCH_TARGET, justifyContent: 'center' },
  linkText: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  dangerText: { color: colours.danger, fontFamily: fonts.bodyExtraBold },
  pickWrap: { gap: spacing.sm, marginBottom: spacing.lg },
  pickRow: {
    minHeight: MIN_TOUCH_TARGET,
    justifyContent: 'center',
    paddingHorizontal: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
  },
});
