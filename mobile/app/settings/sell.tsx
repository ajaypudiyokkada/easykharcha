import { Redirect, useLocalSearchParams, useRouter } from 'expo-router';
import React, { useCallback, useEffect, useState } from 'react';
import { ActivityIndicator, Pressable, StyleSheet, useWindowDimensions, View } from 'react-native';

import { ApiError } from '../../src/api/client';
import type { Base } from '../../src/api/bases';
import type { SellItem, StockItem } from '../../src/api/stock';
import { useAuth } from '../../src/auth/AuthContext';
import { can } from '../../src/auth/permissions';
import { groupItems } from '../../src/forms/groupItems';
import { sellItemLabel } from '../../src/labels';
import { CategoryOrderSheet } from '../../src/screens/CategoryOrderSheet';
import { SellItemSheet } from '../../src/screens/SellItemSheet';
import { sectorCopyFor } from '../../src/sectorCopy';
import { strings } from '../../src/strings';
import { formatRupees } from '../../src/format';
import { colours, fonts, radii, spacing } from '../../src/theme/tokens';
import {
  AppShell,
  Body,
  Button,
  Checkbox,
  ConfirmDialog,
  EmptyState,
  GroupedList,
  Heading,
  NoAccess,
  ReadError,
  Screen,
  Sheet,
  SkeletonList,
  Small,
  TextField,
  Toast,
} from '../../src/ui';
import { HOME_CONTENT_WIDTH } from '../../src/ui/constants';

const ss = strings.settings.sell;
const sd = strings.dishForm;
const sms = strings.menuScan;

export default function SellItemsSettings() {
  const router = useRouter();
  const { status, user, businesses, authedFetch } = useAuth();
  const business = businesses[0];
  const { width: windowWidth } = useWindowDimensions();
  const permissions = business?.permissions ?? [];
  const params = useLocalSearchParams<{ filter?: string; edit?: string }>();

  const [items, setItems] = useState<SellItem[] | null>(null);
  const [stockItems, setStockItems] = useState<StockItem[] | null>(null);
  const [bases, setBases] = useState<Base[] | null>(null);
  const [loading, setLoading] = useState(true);
  const [failed, setFailed] = useState(false);
  const [search, setSearch] = useState('');
  // "Recipe needed" (no ingredients yet) or "Recipes to check" (an EK estimate awaiting review).
  const [recipeFilter, setRecipeFilter] = useState<'none' | 'unconfirmed' | null>(
    params.filter === 'needs_ingredients'
      ? 'none'
      : params.filter === 'check_recipes'
        ? 'unconfirmed'
        : null,
  );
  const [deleting, setDeleting] = useState<SellItem | 'all' | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [sheetVisible, setSheetVisible] = useState(false);
  const [orderOpen, setOrderOpen] = useState(false);
  const [editingItem, setEditingItem] = useState<SellItem | null>(null);
  const [toast, setToast] = useState<string | null>(null);
  const [openedEditFromParam, setOpenedEditFromParam] = useState(false);
  // Select mode: tick several items, then switch them all to "sold as bought".
  const [selecting, setSelecting] = useState(false);
  const [selected, setSelected] = useState<Set<number>>(new Set());
  const [confirmingBought, setConfirmingBought] = useState(false);
  const [markBusy, setMarkBusy] = useState(false);
  // "Suggest recipes with AI": pick which dishes that still need a recipe EK should look at.
  const [suggesting, setSuggesting] = useState(false);
  const [suggestPicked, setSuggestPicked] = useState<Set<number>>(new Set());
  const [suggestBusy, setSuggestBusy] = useState(false);
  const [suggestError, setSuggestError] = useState<string | null>(null);

  const load = useCallback(() => {
    if (!business) return;
    setLoading(true);
    setFailed(false);
    authedFetch<SellItem[]>(`/businesses/${business.id}/sell-items/?include_inactive=1`)
      .then(setItems)
      .catch(() => setFailed(true))
      .finally(() => setLoading(false));
    authedFetch<StockItem[]>(`/businesses/${business.id}/stock-items/`)
      .then(setStockItems)
      .catch(() => setStockItems([]));
    authedFetch<Base[]>(`/businesses/${business.id}/bases/`)
      .then(setBases)
      .catch(() => setBases([]));
  }, [business, authedFetch]);

  useEffect(() => {
    load();
  }, [load]);

  // A count-review gap reason or the Home "needs ingredients" nudge can deep-link straight to one
  // dish's edit sheet, or pre-filter the list — only once items have actually loaded.
  useEffect(() => {
    if (openedEditFromParam || !params.edit || !items) return;
    const target = items.find((item) => item.id === Number(params.edit));
    if (target) {
      setEditingItem(target);
      setSheetVisible(true);
    }
    setOpenedEditFromParam(true);
  }, [params.edit, items, openedEditFromParam]);

  if (status === 'bootstrapping') {
    return (
      <View style={styles.loading}>
        <ActivityIndicator color={colours.primary} />
      </View>
    );
  }
  if (status === 'signedOut' || !user) {
    return <Redirect href="/login" />;
  }
  if (!can(permissions, 'sellitems.manage')) {
    return (
      <AppShell active="settings">
        <Screen maxWidth={HOME_CONTENT_WIDTH}>
          <NoAccess />
        </Screen>
      </AppShell>
    );
  }

  const label = sellItemLabel(business?.business_type ?? '');
  const sector = sectorCopyFor(business?.business_type ?? '');
  const canAddFromMenu = sector.menuScanEnabled && can(permissions, 'sellitems.manage');
  const all = items ?? [];

  const matchingSearch = all.filter((item) =>
    item.name.toLowerCase().includes(search.trim().toLowerCase()),
  );
  // A recipe filter only ever looks at dishes that are on sale (active).
  const filtered = recipeFilter
    ? matchingSearch.filter((item) => item.active && item.recipe_status === recipeFilter)
    : matchingSearch;
  const activeItems = groupItems(filtered.filter((item) => item.active));
  const inactiveItems = filtered.filter((item) => !item.active);
  const unusedInactive = inactiveItems.filter((item) => item.can_delete === true);

  // Only items still made here can be switched; already-bought ones have nothing to tick.
  const pickable = activeItems
    .flatMap((group) => group.items)
    .filter((i) => i.item_kind !== 'bought');
  const selectedItems = all.filter((item) => selected.has(item.id));
  const selectedWithRecipe = selectedItems.filter(
    (item) => item.ingredients.length > 0 || item.bases.length > 0,
  ).length;

  const recipeChips: [typeof recipeFilter, string][] = [
    [null, ss.allFilter],
    ['none', ss.needsIngredientsFilter],
  ];
  if (recipeFilter === 'unconfirmed') recipeChips.push(['unconfirmed', ss.checkRecipesFilter]);

  function toggleSelected(id: number) {
    setSelected((current) => {
      const next = new Set(current);
      if (next.has(id)) next.delete(id);
      else next.add(id);
      return next;
    });
  }

  function stopSelecting() {
    setSelecting(false);
    setSelected(new Set());
  }

  // Dishes made here with no recipe yet (turned-off and bought items are never offered).
  const needRecipe = all.filter(
    (item) => item.active && item.item_kind !== 'bought' && item.recipe_status === 'none',
  );

  function openSuggest() {
    setSuggestPicked(new Set(needRecipe.map((item) => item.id))); // all ticked by default
    setSuggestError(null);
    setSuggesting(true);
  }

  async function startSuggest() {
    if (!business || suggestPicked.size === 0) return;
    setSuggestBusy(true);
    setSuggestError(null);
    try {
      const run = await authedFetch<{ scan_id: number; dishes: number }>(
        `/businesses/${business.id}/ai/ek-setup/for-dishes/`,
        { method: 'POST', body: { dish_ids: [...suggestPicked] } },
      );
      setSuggesting(false);
      router.push(
        `/menu-scan/ek?businessId=${business.id}&scanId=${run.scan_id}&returnTo=settings&count=${run.dishes}`,
      );
    } catch (err) {
      setSuggestError(err instanceof ApiError && err.message ? err.message : ss.suggestFailed);
    } finally {
      setSuggestBusy(false);
    }
  }

  async function confirmMarkBought() {
    if (!business || selected.size === 0) return;
    setMarkBusy(true);
    try {
      const result = await authedFetch<{
        marked: SellItem[];
        skipped: { id: number; name: string; reason: string }[];
      }>(`/businesses/${business.id}/sell-items/mark-bought/`, {
        method: 'POST',
        body: { ids: [...selected], remove_recipe: selectedWithRecipe > 0 },
      });
      setToast(ss.markedToast(result.marked.length, result.skipped));
      stopSelecting();
    } catch {
      setToast(ss.markBoughtFailed);
    } finally {
      setMarkBusy(false);
      setConfirmingBought(false);
      load();
    }
  }

  async function confirmDeletion() {
    if (!business || !deleting) return;
    setDeleteBusy(true);
    try {
      if (deleting === 'all') {
        const result = await authedFetch<{ deleted: number }>(
          `/businesses/${business.id}/sell-items/delete-unused/`,
          { method: 'POST' },
        );
        setToast(ss.deletedManyToast(result.deleted));
      } else {
        await authedFetch(`/businesses/${business.id}/sell-items/${deleting.id}/`, {
          method: 'DELETE',
        });
        setToast(ss.deletedToast);
      }
    } catch (err) {
      // A dish that turned out to have sales says so in the server's own words.
      setToast(err instanceof ApiError && err.status === 409 ? err.message : ss.deleteFailed);
    } finally {
      setDeleteBusy(false);
      setDeleting(null);
      load();
    }
  }

  return (
    <AppShell active="settings">
      <Screen maxWidth={HOME_CONTENT_WIDTH}>
        <Heading level={1}>{ss.title}</Heading>

        <Button
          label={sd.addDish(label)}
          variant="primary"
          onPress={() => {
            setEditingItem(null);
            setSheetVisible(true);
          }}
        />

        {canAddFromMenu ? (
          <Button
            label={sms.entryButton(sector.menuNoun)}
            variant="secondary"
            onPress={() => router.push(`/menu-scan?businessId=${business.id}&returnTo=settings`)}
          />
        ) : null}

        {can(permissions, 'sellitems.manage') && windowWidth >= 1024 ? (
          <Button
            label={strings.recipes.grid.button}
            variant="secondary"
            onPress={() => router.push('/recipes/grid')}
          />
        ) : null}

        {can(permissions, 'sellitems.manage') && needRecipe.length > 0 ? (
          <Button
            label={strings.recipes.setUpRecipes}
            variant="primary"
            onPress={() => router.push('/recipes/best-sellers?returnTo=settings')}
          />
        ) : null}

        {can(permissions, 'sellitems.manage') && needRecipe.length > 0 ? (
          <Button
            label={ss.suggestRecipes(needRecipe.length)}
            variant="secondary"
            onPress={openSuggest}
          />
        ) : null}

        {can(permissions, 'sellitems.manage') && activeItems.length > 1 ? (
          <Button
            label={strings.categoryOrder.button}
            variant="secondary"
            onPress={() => setOrderOpen(true)}
          />
        ) : null}

        <TextField
          label={ss.searchPlaceholder}
          value={search}
          onChangeText={setSearch}
          clearable
          placeholder={ss.searchPlaceholder}
        />

        <View style={styles.chipRow}>
          {recipeChips.map(([key, text]) => {
            const on = recipeFilter === key;
            return (
              <Pressable
                key={String(key)}
                accessibilityRole="button"
                accessibilityState={{ selected: on }}
                onPress={() => setRecipeFilter(key)}
                style={[styles.filterChip, on && styles.filterChipOn]}
              >
                <Small style={[styles.filterChipText, on && styles.filterChipTextOn]}>{text}</Small>
              </Pressable>
            );
          })}
          {can(permissions, 'sellitems.manage') && pickable.length > 0 ? (
            <Pressable
              accessibilityRole="button"
              onPress={() => (selecting ? stopSelecting() : setSelecting(true))}
              style={[styles.filterChip, styles.selectChip]}
            >
              <Small style={styles.filterChipText}>{selecting ? ss.selectDone : ss.select}</Small>
            </Pressable>
          ) : null}
        </View>
        {selecting ? (
          <View style={styles.selectBar}>
            <Small style={styles.selectCount}>{ss.selectedCount(selected.size)}</Small>
            <Pressable
              accessibilityRole="button"
              onPress={() => setSelected(new Set(pickable.map((item) => item.id)))}
            >
              <Small style={styles.filterChipClear}>{ss.selectAllShown(pickable.length)}</Small>
            </Pressable>
            <Button
              label={ss.markBought}
              variant="primary"
              compact
              disabled={selected.size === 0}
              onPress={() => setConfirmingBought(true)}
            />
          </View>
        ) : null}

        {failed ? (
          <ReadError onRetry={load} loading={loading} />
        ) : loading ? (
          <SkeletonList count={3} height={64} />
        ) : filtered.length === 0 ? (
          <EmptyState
            title={ss.empty}
            buttonLabel={sd.addDish(label)}
            onPress={() => {
              setEditingItem(null);
              setSheetVisible(true);
            }}
          />
        ) : (
          <>
            {activeItems.length > 0 ? (
              <View style={styles.section}>
                <Small style={styles.sectionLabel}>{ss.activeSection}</Small>
                <GroupedList
                  groups={activeItems}
                  getKey={(item) => item.id}
                  renderItem={(item) => (
                    <SellRow
                      item={item}
                      selecting={selecting}
                      checked={selected.has(item.id)}
                      onToggle={() => toggleSelected(item.id)}
                      onPress={() => {
                        setEditingItem(item);
                        setSheetVisible(true);
                      }}
                    />
                  )}
                />
              </View>
            ) : null}

            {inactiveItems.length > 0 ? (
              <View style={styles.section}>
                <Small style={styles.sectionLabel}>{ss.inactiveSection}</Small>
                {unusedInactive.length > 0 ? (
                  <Button
                    label={ss.deleteUnused(unusedInactive.length)}
                    variant="danger"
                    onPress={() => setDeleting('all')}
                  />
                ) : null}
                <View style={styles.list}>
                  {inactiveItems.map((item) => (
                    <SellRow
                      key={item.id}
                      item={item}
                      onPress={() => {
                        setEditingItem(item);
                        setSheetVisible(true);
                      }}
                      onDelete={item.can_delete === false ? undefined : () => setDeleting(item)}
                    />
                  ))}
                </View>
              </View>
            ) : null}
          </>
        )}
      </Screen>

      {business ? (
        <CategoryOrderSheet
          visible={orderOpen}
          businessId={business.id}
          onClose={() => setOrderOpen(false)}
          onSaved={() => {
            setOrderOpen(false);
            setToast(strings.categoryOrder.saved);
          }}
        />
      ) : null}

      <SellItemSheet
        visible={sheetVisible}
        business={business}
        editingItem={editingItem}
        existingItems={all}
        stockItems={stockItems}
        bases={bases}
        onStockItemAdded={(item) => setStockItems((current) => [item, ...(current ?? [])])}
        onClose={() => setSheetVisible(false)}
        onSaved={(message) => {
          setSheetVisible(false);
          setToast(message);
          load();
        }}
      />
      <ConfirmDialog
        visible={deleting !== null}
        title={
          deleting === 'all'
            ? ss.deleteUnusedTitle(unusedInactive.length)
            : ss.deleteTitle(deleting?.name ?? '')
        }
        body={deleting === 'all' ? ss.deleteUnusedBody : ss.deleteBody}
        confirmLabel={ss.deleteConfirm}
        cancelLabel={ss.deleteCancel}
        confirmLoading={deleteBusy}
        onConfirm={() => void confirmDeletion()}
        onCancel={() => setDeleting(null)}
      />
      <Sheet visible={suggesting} onClose={() => setSuggesting(false)} title={ss.suggestTitle}>
        <View style={styles.suggestSheet}>
          <Small style={styles.rowMeta}>{ss.suggestHelp}</Small>
          <Button
            label={ss.suggestGo(suggestPicked.size)}
            onPress={() => void startSuggest()}
            loading={suggestBusy}
            disabled={suggestPicked.size === 0}
          />
          {suggestError ? <Small style={styles.suggestError}>{suggestError}</Small> : null}
          {needRecipe.map((item) => (
            <Checkbox
              key={item.id}
              checked={suggestPicked.has(item.id)}
              onChange={(on) =>
                setSuggestPicked((current) => {
                  const next = new Set(current);
                  if (on) next.add(item.id);
                  else next.delete(item.id);
                  return next;
                })
              }
              title={item.name}
            />
          ))}
        </View>
      </Sheet>
      <ConfirmDialog
        visible={confirmingBought}
        title={ss.markBoughtTitle(selected.size)}
        body={ss.markBoughtBody(selectedWithRecipe)}
        confirmLabel={ss.markBoughtConfirm}
        cancelLabel={ss.markBoughtKeep}
        confirmLoading={markBusy}
        confirmColour={selectedWithRecipe > 0 ? undefined : colours.primary}
        onConfirm={() => void confirmMarkBought()}
        onCancel={() => setConfirmingBought(false)}
      />
      <Toast message={toast} onHide={() => setToast(null)} />
    </AppShell>
  );
}

function SellRow({
  item,
  onPress,
  onDelete,
  selecting,
  checked,
  onToggle,
}: {
  item: SellItem;
  onPress: () => void;
  onDelete?: () => void;
  selecting?: boolean;
  checked?: boolean;
  onToggle?: () => void;
}) {
  // Select mode: an item still made here shows a tick box (its price as the small line).
  if (selecting && item.item_kind !== 'bought' && onToggle) {
    return (
      <View style={[styles.row, styles.rowLine]}>
        <View style={styles.tickCell}>
          <Checkbox
            checked={!!checked}
            onChange={onToggle}
            title={item.name}
            helpText={formatRupees(item.selling_price)}
          />
        </View>
      </View>
    );
  }
  return (
    <View style={[styles.row, styles.rowLine]}>
      <Pressable
        accessibilityRole="button"
        accessibilityLabel={item.name}
        onPress={onPress}
        style={[styles.rowPress, !item.active ? styles.rowInactive : null]}
      >
        <View style={styles.rowMain}>
          <View style={styles.rowTitleLine}>
            <Body style={styles.rowName}>{item.name}</Body>
            {item.item_kind === 'bought' ? <Badge label={ss.boughtBadge} /> : null}
            {item.item_kind !== 'bought' && item.recipe_status === 'none' ? (
              <Badge label={ss.needsIngredientsBadge} />
            ) : null}
            {item.recipe_status === 'unconfirmed' ? (
              <Badge label={ss.estimateConfirmBadge} warning />
            ) : null}
          </View>
          <Small style={styles.rowMeta}>
            {formatRupees(item.selling_price)}
            {item.portion_label ? ` · ${item.portion_label}` : ''}
          </Small>
        </View>
      </Pressable>
      {onDelete ? (
        <View style={styles.rowAction}>
          <Button label={ss.deleteButton} variant="danger" compact onPress={onDelete} />
        </View>
      ) : null}
    </View>
  );
}

/** A plain pill badge — "Needs ingredients" (muted, routine) vs "Estimate - confirm" (warning,
 * needs review) — same small local pattern as counts/[id].tsx's own Badge, not promoted to a shared
 * component for just two call sites. */
function Badge({ label, warning }: { label: string; warning?: boolean }) {
  return (
    <View style={[styles.badge, warning ? styles.badgeWarning : null]}>
      <Small style={styles.badgeText}>{label}</Small>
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
  section: {
    gap: spacing.sm,
  },
  sectionLabel: {
    color: colours.muted,
    fontFamily: fonts.bodyExtraBold,
  },
  list: {
    gap: spacing.sm,
  },
  chipRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: spacing.sm,
  },
  filterChip: {
    minHeight: 44,
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'center',
    borderWidth: 2,
    borderColor: colours.mint,
    backgroundColor: colours.card,
    borderRadius: radii.pill,
    paddingHorizontal: spacing.md,
  },
  filterChipOn: {
    borderColor: colours.primary,
    backgroundColor: colours.mint,
  },
  selectChip: {
    marginLeft: 'auto',
    borderColor: colours.primary,
  },
  filterChipText: {
    fontFamily: fonts.bodyBold,
  },
  filterChipTextOn: {
    fontFamily: fonts.bodyExtraBold,
  },
  selectBar: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: spacing.md,
    padding: spacing.md,
    borderWidth: 2,
    borderColor: colours.primary,
    borderRadius: radii.md,
    backgroundColor: colours.card,
  },
  selectCount: {
    fontFamily: fonts.bodyExtraBold,
  },
  filterChipClear: {
    color: colours.primary,
    fontFamily: fonts.bodyExtraBold,
  },
  row: {
    minHeight: 60,
    justifyContent: 'center',
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    paddingHorizontal: spacing.md,
    paddingVertical: spacing.sm,
  },
  suggestSheet: {
    gap: spacing.sm,
    marginBottom: spacing.lg,
  },
  suggestError: {
    color: colours.danger,
    fontFamily: fonts.bodyBold,
  },
  tickCell: {
    flex: 1,
    minWidth: 0,
  },
  rowInactive: {
    opacity: 0.6,
  },
  rowLine: {
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.sm,
  },
  rowPress: {
    flex: 1,
    minWidth: 0,
    minHeight: 44,
    justifyContent: 'center',
  },
  rowAction: {
    width: 96,
  },
  rowMain: {
    gap: 2,
  },
  rowTitleLine: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    alignItems: 'center',
    gap: spacing.sm,
  },
  rowName: {
    fontFamily: fonts.bodyExtraBold,
  },
  rowMeta: {
    color: colours.muted,
  },
  badge: {
    minHeight: 24,
    justifyContent: 'center',
    paddingHorizontal: spacing.sm,
    borderRadius: radii.pill,
    backgroundColor: colours.muted,
  },
  badgeWarning: {
    backgroundColor: colours.warning,
  },
  badgeText: {
    color: colours.card,
    fontFamily: fonts.bodyExtraBold,
  },
});
