import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Pressable, StyleSheet, View } from 'react-native';

import type { Base } from '../api/bases';
import { ApiError } from '../api/client';
import type { Business } from '../api/business';
import type { SellItem, StockItem } from '../api/stock';
import { useAuth } from '../auth/AuthContext';
import {
  basesPayload,
  DishRecipeForm,
  dishToDraft,
  EMPTY_DISH_DRAFT,
  ingredientsPayload,
  type DishDraft,
} from '../forms/DishRecipeForm';
import type { StockItemDraft } from '../forms/StockItemForm';
import { guessUnit } from '../forms/unitGuess';
import { validateBoughtDraft, validateDishDraft } from '../forms/validateDish';
import { strings } from '../strings';
import { spacing } from '../theme/tokens';
import { SayRecipeSheet, type Understood } from '../recipes/SayRecipeSheet';
import { Body, ConfirmDialog, Sheet, Small } from '../ui';
import { scrollToFirstError } from '../ui/scrollToError';
import { colours, fonts, radii } from '../theme/tokens';

const sd = strings.dishForm;
const ai = strings.addItem;

type Props = {
  visible: boolean;
  /** The business this dish belongs to — the caller's own active/onboarding business, since
   * that's not always `businesses[0]` (e.g. onboarding a second business). */
  business: Business | undefined;
  onClose: () => void;
  /** Called once the save succeeds, with a toast message to show. */
  onSaved: (message: string) => void;
  /** Linkable (active) stock items for the ingredient picker — null while loading. */
  stockItems: StockItem[] | null;
  /** Step 42b1c1: this business's batch recipes, for the "use a batch recipe" picker — undefined
   * hides that section entirely. */
  bases?: Base[] | null;
  /** New stock items added inline via the picker's "+ Add a new item" land here too, so the
   * picker's own list (and Settings' "What you buy", once reopened) sees them. */
  onStockItemAdded: (item: StockItem) => void;
  /** null means "Add a dish" (create); otherwise this is the dish being edited. */
  editingItem: SellItem | null;
  existingItems: SellItem[];
};

/**
 * The dish add/edit sheet (Step 22a), reused by both Settings' "What you sell" and (Step 22a2) the
 * onboarding wizard's "What you sell" step — one dish, its portion and its full ingredient list,
 * via DishRecipeForm. Create (editingItem null) posts sell-items/; edit PATCHes sell-items/<id>/ —
 * both always land at recipe_status=confirmed, since the form requires at least one valid
 * ingredient before Save does anything.
 */
export function SellItemSheet({
  visible,
  business,
  onClose,
  onSaved,
  stockItems,
  bases,
  onStockItemAdded,
  editingItem,
  existingItems,
}: Props) {
  const { authedFetch } = useAuth();

  const [draft, setDraft] = useState<DishDraft>(EMPTY_DISH_DRAFT);
  const [errors, setErrors] = useState<ReturnType<typeof validateDishDraft>>({});
  const [formError, setFormError] = useState<string | null>(null);
  const [shortCodeError, setShortCodeError] = useState<string | undefined>();
  const [saving, setSaving] = useState(false);
  // Creating starts with "How do you sell it?"; editing keeps the item's own kind.
  const [kind, setKind] = useState<'made' | 'bought' | null>(null);
  // "Remove its recipe?" — asked when a dish that has a recipe is switched to sold as bought.
  const [confirmRemove, setConfirmRemove] = useState(false);
  const [saying, setSaying] = useState(false);
  // The unit is guessed from the name until the owner picks one themselves.
  const unitTouched = useRef(false);

  const existingGroups = [...new Set(existingItems.map((item) => item.group).filter(Boolean))];
  const stockItemsById = useMemo(() => {
    const map = new Map<number, StockItem>();
    for (const item of stockItems ?? []) map.set(item.id, item);
    return map;
  }, [stockItems]);

  // An existing item's kind can be switched; `switching` is true once it differs from the saved one.
  const savedKind = editingItem?.item_kind ?? 'made';
  const switching = !!editingItem && kind !== null && kind !== savedKind;
  const switchingToBought = switching && kind === 'bought';

  const typedName = draft.name.trim().toLowerCase();
  const sameNameStock =
    kind === 'bought' && typedName
      ? ((stockItems ?? []).find((item) => item.name.trim().toLowerCase() === typedName) ?? null)
      : null;
  const linkCandidate = !editingItem ? sameNameStock : null;

  useEffect(() => {
    if (!visible) return;
    setShortCodeError(undefined);
    setDraft(editingItem ? dishToDraft(editingItem) : EMPTY_DISH_DRAFT);
    setKind(editingItem ? (editingItem.item_kind ?? 'made') : null);
    setConfirmRemove(false);
    unitTouched.current = false;
    setErrors({});
    setFormError(null);
  }, [visible, editingItem]);

  /** The Short code message, when the save was refused because of the code, else null. The sheet
   * stays open with everything typed kept; the message appears under the Short code field. */
  function shortCodeMessage(err: unknown): string | null {
    if (!(err instanceof ApiError)) return null;
    const own = err.fieldErrors?.short_code;
    if (own) return own;
    return err.message.startsWith('short_code: ') ? err.message.slice('short_code: '.length) : null;
  }

  function mapError(err: unknown) {
    const codeMessage = shortCodeMessage(err);
    if (codeMessage) {
      setShortCodeError(codeMessage);
      return;
    }
    if (err instanceof ApiError && err.rowErrors && err.rowErrors[0]) {
      setFormError(err.rowErrors[0].message);
    } else if (err instanceof ApiError && (err.kind === 'network' || err.kind === 'timeout')) {
      setFormError(sd.errors.network);
    } else if (err instanceof ApiError) {
      setFormError(err.message || sd.errors.generic);
    } else {
      setFormError(sd.errors.generic);
    }
  }

  async function handleUseTurnedOffItem(id: number): Promise<StockItem> {
    const item = await authedFetch<StockItem>(`/businesses/${business!.id}/stock-items/${id}/`, {
      method: 'PATCH',
      body: { active: true },
    });
    onStockItemAdded(item);
    return item;
  }

  async function handleAddStockItem(stockDraft: StockItemDraft): Promise<StockItem> {
    const results = await authedFetch<StockItem[]>(
      `/businesses/${business!.id}/stock-items/bulk/`,
      {
        method: 'POST',
        body: {
          items: [
            {
              name: stockDraft.name.trim(),
              unit: stockDraft.unit,
              usual_price: stockDraft.usualPrice.trim() || undefined,
              supplier: stockDraft.supplier.trim() || undefined,
              shared: stockDraft.shared,
              goes_off: stockDraft.goesOff,
              shelf_life_days:
                stockDraft.goesOff && stockDraft.shelfLifeDays.trim()
                  ? Number(stockDraft.shelfLifeDays)
                  : undefined,
              group: stockDraft.group.trim() || undefined,
            },
          ],
        },
      },
    );
    const created = results[0];
    onStockItemAdded(created);
    return created;
  }

  /** "Edit" from Say it: the understood lines become rows of this recipe, for the owner to adjust. A
   * new item is created now (the owner chose Edit, and the row needs an item to point at). */
  async function applySpoken(result: Understood) {
    if (!business) return;
    const rows: DishDraft['ingredients'] = [];
    for (const [index, line] of result.lines.entries()) {
      const amount = Number(line.base_quantity);
      if (!(amount > 0)) continue;
      let stockId = line.matched_stock_item_id;
      if (stockId === null) {
        try {
          const [created] = await authedFetch<StockItem[]>(
            `/businesses/${business.id}/stock-items/bulk/`,
            { method: 'POST', body: { items: [{ name: line.name, unit: line.base_unit }] } },
          );
          onStockItemAdded(created);
          stockId = created.id;
        } catch {
          continue;
        }
      }
      rows.push({
        key: `say-${Date.now()}-${index}`,
        stockItemId: stockId,
        entryUnit: null,
        amount: String(amount),
      });
    }
    setDraft((current) => ({
      ...current,
      ingredients: [
        ...current.ingredients.filter((r) => !rows.some((n) => n.stockItemId === r.stockItemId)),
        ...rows,
      ],
    }));
  }

  async function handleSave(removeConfirmed = false) {
    setFormError(null);
    setShortCodeError(undefined);
    // Only dishes on sale own a name: a turned-off one does not block it (the server agrees).
    const others = existingItems.filter((item) => item.active && item.id !== editingItem?.id);
    const isBought = kind === 'bought';
    // A dish can be saved with no ingredients now; it shows "Recipe needed" until it has some.
    const nextErrors = isBought
      ? validateBoughtDraft(draft, others)
      : validateDishDraft(draft, others, true);
    setErrors(nextErrors);
    if (Object.keys(nextErrors).length > 0) {
      setFormError(sd.errors.fixAbove);
      scrollToFirstError();
    }
    if (Object.keys(nextErrors).length > 0 || !business) return;
    const hasRecipe =
      !!editingItem && (editingItem.ingredients.length > 0 || editingItem.bases.length > 0);
    if (switchingToBought && hasRecipe && !removeConfirmed) {
      setConfirmRemove(true);
      return;
    }
    // An existing item with no recipe yet is left as it is when still saved without one.
    const leaveRecipe =
      !!editingItem &&
      editingItem.ingredients.length === 0 &&
      editingItem.bases.length === 0 &&
      draft.ingredients.length === 0 &&
      draft.bases.length === 0;

    const body = {
      name: draft.name.trim(),
      selling_price: draft.sellingPrice.trim(),
      portion_label: isBought ? '' : draft.portionLabel.trim(),
      group: draft.group.trim(),
      short_code: draft.shortCode.trim().toLowerCase(),
      food_type: draft.foodType,
      ...(isBought || leaveRecipe
        ? {}
        : {
            ingredients: ingredientsPayload(draft, stockItemsById),
            bases: basesPayload(draft),
          }),
      ...(editingItem && switching && !isBought ? { item_kind: 'made' } : {}),
      ...(isBought && (!editingItem || switchingToBought)
        ? {
            item_kind: 'bought',
            ...(switchingToBought ? { remove_recipe: true } : {}),
            bought:
              (draft.linkStockItemId ??
                (switchingToBought ? (sameNameStock?.id ?? null) : null)) !== null
                ? { stock_item: draft.linkStockItemId ?? sameNameStock?.id }
                : {
                    unit: draft.unit,
                    ...(draft.packSize.trim()
                      ? {
                          pack_size_base_qty: draft.packSize.trim().replace(',', '.'),
                          pack_name: draft.packName,
                        }
                      : {}),
                    ...(draft.buyingPrice.trim()
                      ? { usual_price: draft.buyingPrice.trim().replace(',', '.') }
                      : {}),
                  },
          }
        : {}),
      ...(editingItem ? { active: draft.active } : {}),
    };

    setSaving(true);
    try {
      if (editingItem) {
        const saved = await authedFetch<SellItem>(
          `/businesses/${business.id}/sell-items/${editingItem.id}/`,
          { method: 'PATCH', body },
        );
        const stockId = saved.ingredients[0]?.stock_item;
        if (switchingToBought && stockId && !stockItemsById.has(stockId)) {
          // The stock item was created by the switch: hand it to the caller's lists too.
          authedFetch<StockItem>(`/businesses/${business.id}/stock-items/${stockId}/`)
            .then(onStockItemAdded)
            .catch(() => {});
        }
      } else {
        const created = await authedFetch<SellItem>(`/businesses/${business.id}/sell-items/`, {
          method: 'POST',
          body,
        });
        if (isBought && draft.linkStockItemId === null) {
          // The linked stock item was created on the server: hand it to the caller's lists too.
          const stockId = created.ingredients[0]?.stock_item;
          if (stockId) {
            authedFetch<StockItem>(`/businesses/${business.id}/stock-items/${stockId}/`)
              .then(onStockItemAdded)
              .catch(() => {});
          }
        }
      }
      onSaved(editingItem ? sd.savedToast : sd.addedToast);
    } catch (err) {
      mapError(err);
    } finally {
      setSaving(false);
    }
  }

  return (
    <Sheet
      visible={visible}
      onClose={onClose}
      title={editingItem ? sd.editSheetTitle : ai.sheetTitle}
    >
      <View style={styles.formWrap}>
        {kind === null ? (
          <View style={styles.choice}>
            <Body style={styles.choiceTitle}>{ai.howTitle}</Body>
            {(
              [
                ['bought', ai.boughtTitle, ai.boughtHint],
                ['made', ai.madeTitle, ai.madeHint],
              ] as const
            ).map(([key, title, hint]) => (
              <Pressable
                key={key}
                accessibilityRole="button"
                onPress={() => {
                  setKind(key);
                  setDraft((current) => ({ ...current, itemKind: key }));
                }}
                style={styles.choiceCard}
              >
                <Body style={styles.choiceCardTitle}>{title}</Body>
                <Small style={styles.choiceCardHint}>{hint}</Small>
              </Pressable>
            ))}
          </View>
        ) : null}
        {kind !== null && editingItem ? (
          <View style={styles.switchWrap}>
            <Small style={styles.switchTitle}>{ai.switchKind.title}</Small>
            <View style={styles.switchRow} accessibilityRole="radiogroup">
              {(
                [
                  ['made', ai.switchKind.made],
                  ['bought', ai.switchKind.bought],
                ] as const
              ).map(([key, label]) => {
                const selected = kind === key;
                return (
                  <Pressable
                    key={key}
                    accessibilityRole="radio"
                    accessibilityState={{ selected }}
                    accessibilityLabel={label}
                    onPress={() => {
                      setKind(key);
                      setDraft((current) => ({ ...current, itemKind: key }));
                    }}
                    style={[styles.switchOption, selected && styles.switchOptionOn]}
                  >
                    <Small style={[styles.switchLabel, selected && styles.switchLabelOn]}>
                      {label}
                    </Small>
                  </Pressable>
                );
              })}
            </View>
            {switchingToBought && sameNameStock ? (
              <Small style={styles.switchHint}>{ai.switchKind.reuses(sameNameStock.name)}</Small>
            ) : null}
            {switching && kind === 'made' ? (
              <Small style={styles.switchHint}>{ai.switchKind.toMadeHint}</Small>
            ) : null}
          </View>
        ) : null}
        {kind !== null && !editingItem ? (
          <Pressable accessibilityRole="button" onPress={() => setKind(null)}>
            <Small style={styles.changeKind}>
              {kind === 'bought' ? ai.boughtTitle : ai.madeTitle} · {ai.changeKind}
            </Small>
          </Pressable>
        ) : null}
        {kind !== null ? (
          <DishRecipeForm
            mode={kind}
            linkCandidate={linkCandidate}
            showBoughtStock={switchingToBought && !sameNameStock}
            value={draft}
            onChange={(patch) => {
              if ('shortCode' in patch) setShortCodeError(undefined);
              if ('unit' in patch) unitTouched.current = true;
              setDraft((current) => {
                const next = { ...current, ...patch };
                if (kind === 'bought' && !editingItem && !unitTouched.current && 'name' in patch) {
                  const guess = guessUnit(next.name, next.group);
                  if (guess) next.unit = guess;
                }
                return next;
              });
            }}
            errors={{ ...errors, shortCode: shortCodeError }}
            businessType={business?.business_type ?? ''}
            stockItems={stockItems}
            bases={bases}
            onAddStockItem={handleAddStockItem}
            onUseTurnedOffItem={handleUseTurnedOffItem}
            onSay={kind === 'made' ? () => setSaying(true) : undefined}
            existingGroups={existingGroups}
            showActive={Boolean(editingItem)}
            formError={formError}
            onSave={() => handleSave()}
            saving={saving}
            saveLabel={sd.save}
          />
        ) : null}
        <SayRecipeSheet
          visible={saying}
          onClose={() => setSaying(false)}
          sellItemId={editingItem?.id ?? null}
          onEdit={(result) => void applySpoken(result)}
          onSaved={() => {
            setSaying(false);
            onSaved(sd.savedToast);
          }}
        />
        <ConfirmDialog
          visible={confirmRemove}
          title={ai.switchKind.removeRecipeTitle}
          body={ai.switchKind.removeRecipeBody(draft.name.trim() || editingItem?.name || '')}
          confirmLabel={ai.switchKind.removeRecipeConfirm}
          cancelLabel={ai.switchKind.removeRecipeKeep}
          onConfirm={() => {
            setConfirmRemove(false);
            void handleSave(true);
          }}
          onCancel={() => setConfirmRemove(false)}
        />
      </View>
    </Sheet>
  );
}

const styles = StyleSheet.create({
  formWrap: {
    marginBottom: spacing.lg,
    gap: spacing.md,
    minWidth: 0,
  },
  choice: { gap: spacing.md },
  choiceTitle: { fontFamily: fonts.bodyExtraBold },
  choiceCard: {
    minHeight: 88,
    padding: spacing.lg,
    gap: spacing.xs,
    justifyContent: 'center',
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.lg,
    backgroundColor: colours.card,
  },
  choiceCardTitle: { fontFamily: fonts.bodyExtraBold },
  choiceCardHint: { color: colours.muted },
  changeKind: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  switchWrap: { gap: spacing.xs },
  switchTitle: { fontFamily: fonts.bodyExtraBold },
  switchRow: { flexDirection: 'row', gap: spacing.sm },
  switchOption: {
    flex: 1,
    minHeight: 44,
    alignItems: 'center',
    justifyContent: 'center',
    paddingHorizontal: spacing.sm,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.lg,
    backgroundColor: colours.card,
  },
  switchOptionOn: { borderColor: colours.primary, backgroundColor: colours.mint },
  switchLabel: { fontFamily: fonts.bodyBold, textAlign: 'center' },
  switchLabelOn: { fontFamily: fonts.bodyExtraBold },
  switchHint: { color: colours.muted },
});
