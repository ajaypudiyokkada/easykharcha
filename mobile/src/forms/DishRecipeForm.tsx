import React, { useEffect, useMemo, useState } from 'react';
import {
  ActivityIndicator,
  Platform,
  Pressable,
  StyleSheet,
  View,
  type TextInput,
} from 'react-native';

import type { Base } from '../api/bases';
import { ApiError } from '../api/client';
import type { SellItem, StockItem } from '../api/stock';
import type { UnitValue } from '../constants/units';
import { sectorCopyFor } from '../sectorCopy';
import { strings } from '../strings';
import { Banner, Body, Button, Icon, Small, TextField, Toggle } from '../ui';
import { MIN_TOUCH_TARGET } from '../ui/constants';
import { colours, fonts, radii, spacing } from '../theme/tokens';
import { scrollToFirstError } from '../ui/scrollToError';
import { displayQuantity, parseDecimalInput, unitFamily } from '../units';
import { formatRupees } from '../format';
import { splitMainItems } from '../recipes/mainItems';
import { plateCost, rowCost } from './plateCost';
import { groupItems } from './groupItems';
import { FoodMark } from '../orders/FoodMark';
import type { FoodType } from '../api/stock';
import { defaultEntryUnit, lacksPackSize, QuantityInput } from './QuantityInput';
import { emptyStockItemDraft, StockItemForm, type StockItemDraft } from './StockItemForm';
import { PackSizeField } from './PackSizeField';
import { LOOSE_PACK } from './packs';
import { UnitPicker } from './UnitPicker';

const sd = strings.dishForm;
const sMain = strings.mainItems;
const ai = strings.addItem;
const s3 = strings.setup.step3;
const bs = strings.settings.bases;

let nextRowKey = 0;

export type DishIngredientDraft = {
  /** Stable per-row key for list rendering/removal — not sent to the server. */
  key: string;
  stockItemId: number | null;
  /** What unit `amount` is typed in — null means the stock item's own base unit. See units.ts. */
  entryUnit: string | null;
  amount: string;
};

/** Step 42b1c1: one batch recipe ("base") a dish uses, grams/ml per portion — no entry-unit
 * conversion, since a base's own batch unit is already g/ml (see BaseRecipeForm). */
export type DishBaseDraft = {
  key: string;
  baseId: number | null;
  amount: string;
};

const FOOD_TYPES: FoodType[] = ['', 'veg', 'non_veg', 'egg'];

export type DishDraft = {
  name: string;
  sellingPrice: string;
  portionLabel: string;
  group: string;
  shortCode: string;
  foodType: FoodType;
  ingredients: DishIngredientDraft[];
  bases: DishBaseDraft[];
  active: boolean;
  /** Setup UX step 1: "made" is a dish with ingredients; "bought" is sold as bought (a can of
   * Coke), kept 1:1 with a stock item. The next fields only matter for "bought". */
  itemKind: 'made' | 'bought';
  unit: UnitValue | '';
  /** Pieces in one pack ("1 pack = 24 pieces"); blank when not bought in packs. */
  packSize: string;
  /** crate, box, case, carton or pack. */
  packName: string;
  buyingPrice: string;
  /** An existing stock item to link to instead of creating a new one. */
  linkStockItemId: number | null;
};

export const EMPTY_DISH_DRAFT: DishDraft = {
  name: '',
  sellingPrice: '',
  portionLabel: '',
  group: '',
  shortCode: '',
  foodType: '',
  ingredients: [],
  bases: [],
  active: true,
  itemKind: 'made',
  unit: 'piece',
  packSize: '',
  packName: LOOSE_PACK,
  buyingPrice: '',
  linkStockItemId: null,
};

/** Builds the `ingredients` the server expects — each row's amount sent as typed, plus its entry
 * unit; the server converts it down to the stock item's base unit (see stock/units.py's
 * convert_entry_quantity). Only call once validateDishDraft has confirmed every row is complete. */
export function ingredientsPayload(
  draft: DishDraft,
  stockItemsById: Map<number, StockItem>,
): { stock_item: number; quantity: string; entry_unit: string | null }[] {
  return draft.ingredients.map((row) => {
    const stockItem = stockItemsById.get(row.stockItemId as number)!;
    return {
      stock_item: stockItem.id,
      quantity: row.amount.trim().replace(',', '.'),
      entry_unit: row.entryUnit,
    };
  });
}

export function dishToDraft(item: SellItem): DishDraft {
  return {
    name: item.name,
    sellingPrice: item.selling_price,
    portionLabel: item.portion_label,
    group: item.group,
    shortCode: item.short_code ?? '',
    foodType: item.food_type ?? '',
    active: item.active,
    itemKind: item.item_kind ?? 'made',
    unit: 'piece',
    packSize: '',
    packName: LOOSE_PACK,
    buyingPrice: '',
    linkStockItemId: null,
    // Every saved ingredient — whether typed by hand, imported from a menu, or AI-estimated — is
    // already stored in the stock item's base unit, so it's shown rolled up for display, same as
    // every other screen; the owner can still retype it in a different entry unit from here.
    ingredients: item.ingredients.map((ingredient) => ({
      key: `existing-${ingredient.id}`,
      stockItemId: ingredient.stock_item,
      entryUnit: ingredient.display_unit,
      amount: ingredient.display_quantity,
    })),
    bases: item.bases.map((link) => ({
      key: `existing-base-${link.id}`,
      baseId: link.base,
      amount: link.quantity,
    })),
  };
}

/** Builds the `bases` the server expects for a dish save — parallel to ingredientsPayload. */
export function basesPayload(draft: DishDraft): { base: number; quantity: string }[] {
  return draft.bases.map((row) => ({
    base: row.baseId as number,
    quantity: row.amount.trim().replace(',', '.'),
  }));
}

/** Step 45b1c2b (docs/BASES_PLAN.md sec 5): "This dish uses about 90 g onion, ... through the
 * base" — the raw ingredients one portion's worth of `amount` (the base's own batch unit, g/ml)
 * actually works out to, mirroring base_expansion.py's contribution formula
 * (`quantity * (quantity_per_1000 / batch_yield_qty)`) client-side for display only; nothing here
 * is sent to the server. Returns null until the row has a base picked and a valid amount typed. */
export function baseRawEquivalentNote(base: Base | null, amount: string): string | null {
  if (!base || base.ingredients.length === 0) return null;
  const portionAmount = parseDecimalInput(amount);
  if (portionAmount === null || portionAmount <= 0) return null;
  const batchYield = Number(base.batch_yield_qty);
  if (!Number.isFinite(batchYield) || batchYield <= 0) return null;

  const parts = base.ingredients.map((ingredient) => {
    const raw = portionAmount * (Number(ingredient.quantity_per_1000) / batchYield);
    const [qty, unit] = displayQuantity(raw, base.unit);
    return `${qty} ${unit} ${ingredient.stock_item_name}`;
  });
  return bs.rawEquivalentNote(parts.join(', '));
}

function newRowKey(): string {
  nextRowKey += 1;
  return `new-${nextRowKey}`;
}

export type DishRowErrors = { stockItem?: string; amount?: string };

export type DishFieldErrors = {
  name?: string;
  price?: string;
  unit?: string;
  packSize?: string;
  buyingPrice?: string;
  /** Shown under the Short code field (for example a code another item already uses). */
  shortCode?: string;
  /** A general message shown under the ingredient list — "add at least one" or "fix the rows
   * below" — the per-row detail lives in `rows`. */
  ingredients?: string;
  rows?: Record<string, DishRowErrors>;
};

type Props = {
  value: DishDraft;
  onChange: (patch: Partial<DishDraft>) => void;
  errors?: DishFieldErrors;
  /** Drives every sector-varying placeholder and wording — see sectorCopy.ts. */
  businessType: string;
  /** Linkable (active) stock items — null while still loading. */
  stockItems: StockItem[] | null;
  /** "made" (the default, a dish with ingredients) or "bought" (sold as bought: a unit, optional
   * pack size and buying price instead of ingredients). */
  mode?: 'made' | 'bought';
  /** An existing stock item with this item's name, offered as a link in "bought" mode. */
  linkCandidate?: StockItem | null;
  /** Editing normally hides the stock fields of a bought item (its stock item is already set);
   * true while an existing dish is being switched to "sold as bought" and needs them. */
  showBoughtStock?: boolean;
  /** Saves one new stock item (the picker's "+ Add a new item") and returns it — the caller owns
   * the actual request, since this form has no fetch access of its own. */
  onAddStockItem: (draft: StockItemDraft) => Promise<StockItem>;
  /** R6: opens "Say the recipe". Absent where it is not offered. */
  onSay?: () => void;
  /** Switches a turned-off stock item back on (used when its old unit is kept). */
  onUseTurnedOffItem?: (id: number) => Promise<StockItem>;
  /** Step 42b1c1: this business's batch recipes ("bases"), for the "use a batch recipe" picker —
   * undefined/null hides the section entirely (a caller that hasn't wired bases in yet). */
  bases?: Base[] | null;
  existingGroups?: string[];
  /** Settings' edit sheet shows this; a brand-new dish never does. */
  showActive?: boolean;
  nameFieldRef?: React.Ref<TextInput>;
  onSave: () => void;
  saving?: boolean;
  saveLabel: string;
  formError?: string | null;
  /**
   * A future batch-confirm flow (AI/scan estimates reviewed one dish at a time) can drive this same
   * form through a "Dish 3 of 10 / Skip / Confirm and next" header instead of a plain Save button —
   * nothing creates that flow yet, so nothing passes these props this step.
   */
  stepLabel?: string;
  onSkip?: () => void;
  skipLabel?: string;
};

const SEARCH_ABOVE_ITEMS = 6;

/**
 * The dish form shared by Settings' "Add a dish" and its edit sheet (Step 22a) — name, price,
 * portion, group and a multi-row ingredient list (each row: a stock item, picked from a grouped,
 * searchable list with an inline "add a new stock item" escape hatch, and an amount in g/ml/pieces
 * or the stock item's own unit, converted before it's saved). Owns its own Save button (unlike the
 * thinner StockItemForm) since the ingredient list has its own, fairly involved,
 * pick-then-fill-in flow.
 */
export function DishRecipeForm({
  value,
  onChange,
  errors,
  businessType,
  stockItems,
  onAddStockItem,
  onSay,
  onUseTurnedOffItem,
  mode = 'made',
  linkCandidate,
  showBoughtStock = false,
  bases,
  existingGroups,
  showActive,
  nameFieldRef,
  onSave,
  saving,
  saveLabel,
  formError,
  stepLabel,
  onSkip,
  skipLabel,
}: Props) {
  const cfg = sectorCopyFor(businessType);
  const bought = mode === 'bought';
  const [pickerOpen, setPickerOpen] = useState(false);
  const [search, setSearch] = useState('');
  const [addingStockItem, setAddingStockItem] = useState(false);
  const [newItemDraft, setNewItemDraft] = useState<StockItemDraft>(() =>
    emptyStockItemDraft(businessType),
  );
  const [newItemFieldErrors, setNewItemFieldErrors] = useState<{ name?: string; unit?: string }>(
    {},
  );
  const [newItemError, setNewItemError] = useState<string | null>(null);
  const [savingNewItem, setSavingNewItem] = useState(false);
  // The existing item a typed-in "new" name clashes with, so "Use existing item" can link it.
  const [duplicateItem, setDuplicateItem] = useState<StockItem | null>(null);
  // A turned-off item with this name exists but counts in another kind of unit.
  const [oldItemClash, setOldItemClash] = useState<{ id: number; message: string } | null>(null);
  // The ingredient row just added: scrolled into view with its Amount box focused (web).
  const [justAdded, setJustAdded] = useState<{ key: string; message?: string } | null>(null);

  useEffect(() => {
    if (!justAdded || Platform.OS !== 'web' || typeof document === 'undefined') return;
    const timer = setTimeout(() => {
      const el = document.getElementById(`ing-${justAdded.key}`);
      el?.scrollIntoView({ behavior: 'smooth', block: 'center' });
      (el?.querySelector('input') as HTMLInputElement | null)?.focus();
    }, 80);
    return () => clearTimeout(timer);
  }, [justAdded]);

  function findStockItemByName(name: string): StockItem | null {
    const key = name.trim().replace(/\s+/g, ' ').toLowerCase();
    if (!key) return null;
    return (
      (stockItems ?? []).find(
        (item) => item.name.trim().replace(/\s+/g, ' ').toLowerCase() === key,
      ) ?? null
    );
  }

  const stockItemsById = useMemo(() => {
    const map = new Map<number, StockItem>();
    for (const item of stockItems ?? []) map.set(item.id, item);
    return map;
  }, [stockItems]);

  // R1: the editor shows main items only. Salt, spices, oil and the like from older recipes are kept,
  // collapsed under "Other items from before".
  const [showOther, setShowOther] = useState(false);
  const isConsumableRow = (row: DishIngredientDraft) =>
    row.stockItemId !== null && !!stockItemsById.get(row.stockItemId)?.is_consumable;
  // The three costliest lines are the main items; every other line (and any consumable) sits under
  // "Other items" and is kept until the owner removes it.
  const { main: mainRows, other: otherRows } = splitMainItems(
    value.ingredients.map((row) => ({
      row,
      consumable: isConsumableRow(row),
      cost: rowCost(
        row,
        row.stockItemId !== null ? stockItemsById.get(row.stockItemId) : undefined,
      ),
      fresh: row.amount.trim() === '',
    })),
  );
  const cost = plateCost(value.ingredients, stockItemsById, value.sellingPrice);
  const hasAmounts = value.ingredients.some((row) => row.amount.trim() !== '');
  const showPackHint = mainRows.some((row) => {
    const item = row.stockItemId !== null ? stockItemsById.get(row.stockItemId) : undefined;
    return item ? lacksPackSize(item) : false;
  });

  const pickedIds = new Set(value.ingredients.map((row) => row.stockItemId));
  const pickable = (stockItems ?? []).filter(
    (item) => !pickedIds.has(item.id) && !item.is_consumable,
  );
  const filtered = useMemo(() => {
    const key = search.trim().toLowerCase();
    return key ? pickable.filter((item) => item.name.toLowerCase().includes(key)) : pickable;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [pickable, search]);
  const grouped = useMemo(() => groupItems(filtered), [filtered]);

  function setRows(rows: DishIngredientDraft[]) {
    onChange({ ingredients: rows });
  }

  function addIngredientRow(stockItem: StockItem, message?: string) {
    const key = newRowKey();
    setJustAdded({ key, message });
    setRows([
      ...value.ingredients,
      {
        key,
        stockItemId: stockItem.id,
        // Recipe amounts are small (grams/ml per portion) — defaults to the item's own base unit,
        // not its kg/L major unit (see QuantityInput.defaultEntryUnit).
        entryUnit: defaultEntryUnit(stockItem, 'base'),
        amount: stockItem.unit_family === 'count' ? '1' : '',
      },
    ]);
    setPickerOpen(false);
    setSearch('');
  }

  function updateRow(key: string, patch: Partial<DishIngredientDraft>) {
    setRows(value.ingredients.map((row) => (row.key === key ? { ...row, ...patch } : row)));
  }

  function removeRow(key: string) {
    setRows(value.ingredients.filter((row) => row.key !== key));
  }

  const [basePickerOpen, setBasePickerOpen] = useState(false);
  const basesById = useMemo(() => {
    const map = new Map<number, Base>();
    for (const base of bases ?? []) map.set(base.id, base);
    return map;
  }, [bases]);
  const pickedBaseIds = new Set(value.bases.map((row) => row.baseId));
  const pickableBases = (bases ?? []).filter((base) => !pickedBaseIds.has(base.id));

  function setBaseRows(rows: DishBaseDraft[]) {
    onChange({ bases: rows });
  }

  function addBaseRow(base: Base) {
    setBaseRows([...value.bases, { key: newRowKey(), baseId: base.id, amount: '' }]);
    setBasePickerOpen(false);
  }

  function updateBaseRow(key: string, patch: Partial<DishBaseDraft>) {
    setBaseRows(value.bases.map((row) => (row.key === key ? { ...row, ...patch } : row)));
  }

  function removeBaseRow(key: string) {
    setBaseRows(value.bases.filter((row) => row.key !== key));
  }

  function linkExistingItem(item: StockItem) {
    addIngredientRow(item, sd.usingExisting(item.name));
    setAddingStockItem(false);
    setNewItemDraft(emptyStockItemDraft(businessType));
    setNewItemFieldErrors({});
    setDuplicateItem(null);
    setNewItemError(null);
  }

  async function useOldItem() {
    if (!oldItemClash || !onUseTurnedOffItem) return;
    setSavingNewItem(true);
    try {
      const item = await onUseTurnedOffItem(oldItemClash.id);
      addIngredientRow(item, sd.restoredAdded(item.name));
      setAddingStockItem(false);
      setNewItemDraft(emptyStockItemDraft(businessType));
      setNewItemFieldErrors({});
      setOldItemClash(null);
    } catch {
      setNewItemError(sd.errors.generic);
    } finally {
      setSavingNewItem(false);
    }
  }

  async function handleAddStockItem() {
    setNewItemError(null);
    setDuplicateItem(null);
    setOldItemClash(null);
    const fieldErrors: { name?: string; unit?: string } = {};
    if (!newItemDraft.name.trim()) fieldErrors.name = s3.errors.nameRequired;
    if (!newItemDraft.unit) fieldErrors.unit = s3.errors.unitRequired;
    // A name already in the list is caught here, before asking the server.
    const clash = fieldErrors.name ? null : findStockItemByName(newItemDraft.name);
    if (clash) {
      fieldErrors.name = sd.alreadyInList(clash.name);
      setDuplicateItem(clash);
    }
    setNewItemFieldErrors(fieldErrors);
    if (Object.keys(fieldErrors).length > 0) {
      scrollToFirstError();
      return;
    }

    setSavingNewItem(true);
    try {
      const created = await onAddStockItem(newItemDraft);
      addIngredientRow(
        created,
        created.restored ? sd.restoredAdded(created.name) : sd.ingredientAdded(created.name),
      );
      setAddingStockItem(false);
      setNewItemDraft(emptyStockItemDraft(businessType));
      setNewItemFieldErrors({});
    } catch (err) {
      const rowErrors = err instanceof ApiError ? (err.rowErrors ?? []) : [];
      const oldItem = rowErrors.find((row) => row.code === 'hidden_unit_mismatch');
      const nameClash = rowErrors.some((row) => row.field === 'name');
      if (oldItem && oldItem.existing_item_id) {
        setNewItemFieldErrors({ name: oldItem.message });
        setOldItemClash({ id: oldItem.existing_item_id, message: oldItem.message });
        scrollToFirstError();
      } else if (nameClash) {
        // The server said the name exists (e.g. the list on screen was out of date).
        setNewItemFieldErrors({ name: sd.alreadyInList(newItemDraft.name.trim()) });
        setDuplicateItem(findStockItemByName(newItemDraft.name));
        scrollToFirstError();
      } else if (err instanceof ApiError && (err.kind === 'network' || err.kind === 'timeout')) {
        setNewItemError(sd.errors.network);
      } else {
        setNewItemError(sd.errors.generic);
      }
    } finally {
      setSavingNewItem(false);
    }
  }

  function renderRow(row: DishIngredientDraft) {
    const stockItem = row.stockItemId !== null ? stockItemsById.get(row.stockItemId) : null;
    const rowError = errors?.rows?.[row.key];
    return (
      <View key={row.key} nativeID={`ing-${row.key}`} style={styles.ingredientRow}>
        <View style={styles.ingredientHead}>
          <Body style={styles.ingredientName}>{stockItem?.name ?? '—'}</Body>
          <Pressable
            accessibilityRole="button"
            accessibilityLabel={`${sd.removeIngredient} ${stockItem?.name ?? ''}`}
            onPress={() => removeRow(row.key)}
            style={styles.removeButton}
          >
            <Icon name="delete" size={18} colour={colours.danger} />
          </Pressable>
        </View>
        {rowError?.stockItem ? <Small style={styles.errorText}>{rowError.stockItem}</Small> : null}

        {stockItem ? (
          <QuantityInput
            label={sd.amountLabel}
            quantity={row.amount}
            onQuantityChange={(amount) => updateRow(row.key, { amount })}
            entryUnit={row.entryUnit}
            onEntryUnitChange={(unit) => updateRow(row.key, { entryUnit: unit })}
            stockItem={stockItem}
            error={rowError?.amount}
            showUnitInLabel
            showConversion
            approximateConversion
          />
        ) : (
          <TextField
            label={sd.amountLabel}
            value={row.amount}
            onChangeText={(amount) => updateRow(row.key, { amount })}
            placeholder={sd.amountPlaceholder}
            keyboardType="decimal-pad"
            error={rowError?.amount}
          />
        )}
      </View>
    );
  }

  return (
    <View style={styles.field}>
      {stepLabel ? (
        <View style={styles.stepRow}>
          <Small style={styles.stepLabel}>{stepLabel}</Small>
          {onSkip ? (
            <Pressable accessibilityRole="button" onPress={onSkip}>
              <Small style={styles.skipLink}>{skipLabel}</Small>
            </Pressable>
          ) : null}
        </View>
      ) : null}

      {formError ? <Banner kind="error">{formError}</Banner> : null}

      <TextField
        ref={nameFieldRef}
        label={sd.nameLabel}
        value={value.name}
        onChangeText={(name) => onChange({ name })}
        placeholder={bought ? ai.boughtNamePlaceholder : cfg.sellNamePlaceholder}
        maxLength={120}
        error={errors?.name}
      />

      <TextField
        label={sd.priceLabel}
        value={value.sellingPrice}
        onChangeText={(sellingPrice) => onChange({ sellingPrice })}
        placeholder={sd.pricePlaceholder}
        keyboardType="decimal-pad"
        error={errors?.price}
      />

      {bought ? (
        <View style={styles.field}>
          <Banner kind="info">{ai.boughtBanner}</Banner>
          {showActive && !showBoughtStock ? null : (
            <>
              {linkCandidate && value.linkStockItemId === null ? (
                <View style={styles.field}>
                  <Small style={styles.introText}>{ai.linkTitle(linkCandidate.name)}</Small>
                  <Button
                    label={ai.linkUse}
                    variant="secondary"
                    onPress={() => onChange({ linkStockItemId: linkCandidate.id })}
                  />
                </View>
              ) : null}
              {value.linkStockItemId !== null ? (
                <View style={styles.field}>
                  <Small style={styles.introText}>{ai.linkUsed}</Small>
                  <Pressable
                    accessibilityRole="button"
                    onPress={() => onChange({ linkStockItemId: null })}
                  >
                    <Small style={styles.addNewButtonText}>{ai.linkUnlink}</Small>
                  </Pressable>
                </View>
              ) : (
                <>
                  <UnitPicker
                    value={value.unit}
                    onChange={(unit: UnitValue) =>
                      onChange(
                        !value.unit || unitFamily(unit) === unitFamily(value.unit)
                          ? { unit }
                          : { unit, packName: LOOSE_PACK, packSize: '' },
                      )
                    }
                    error={errors?.unit}
                  />
                  {value.unit ? (
                    <PackSizeField
                      packName={value.packName}
                      onPackName={(packName) => onChange({ packName })}
                      size={value.packSize}
                      onSize={(packSize) => onChange({ packSize })}
                      unit={value.unit}
                      error={errors?.packSize}
                    />
                  ) : null}
                  <TextField
                    label={ai.buyingPriceLabel(value.unit || 'unit')}
                    value={value.buyingPrice}
                    onChangeText={(buyingPrice) => onChange({ buyingPrice })}
                    placeholder={sd.pricePlaceholder}
                    keyboardType="decimal-pad"
                    error={errors?.buyingPrice}
                  />
                </>
              )}
            </>
          )}
        </View>
      ) : (
        <>
          <TextField
            label={sd.portionLabel}
            value={value.portionLabel}
            onChangeText={(portionLabel) => onChange({ portionLabel })}
            placeholder={cfg.sellPortionPlaceholder}
            maxLength={40}
          />

          <View style={styles.field}>
            <Small style={styles.sectionLabel}>{cfg.usesLabel}</Small>
            <Small style={styles.introText}>{sMain.help}</Small>
            <Banner kind="info">{sMain.infoCard}</Banner>

            {stockItems !== null && stockItems.length === 0 ? (
              <Small style={styles.introText}>{sd.noStockItemsYet}</Small>
            ) : null}

            {mainRows.map(renderRow)}

            {showPackHint ? <Small style={styles.introText}>{sd.missingPackSizeHint}</Small> : null}

            {mainRows.length > 0 && hasAmounts ? (
              <View style={styles.costBox}>
                <Small style={styles.sectionLabel}>{sMain.costTitle}</Small>
                {cost.missing.length > 0 ? (
                  <Small style={styles.introText}>
                    {sMain.priceNotKnown(cost.missing.join(', '))}
                  </Small>
                ) : (
                  <Body style={styles.ingredientName}>
                    {sMain.costPerPlate(formatRupees(cost.total), cost.percent)}
                  </Body>
                )}
              </View>
            ) : null}

            {otherRows.length > 0 ? (
              <View style={styles.otherBox}>
                <View style={styles.ingredientHead}>
                  <Pressable
                    accessibilityRole="button"
                    accessibilityState={{ expanded: showOther }}
                    onPress={() => setShowOther((open) => !open)}
                    style={styles.otherToggle}
                  >
                    <Small style={styles.sectionLabel}>{sMain.otherItems(otherRows.length)}</Small>
                    <Small style={styles.linkText}>{showOther ? sMain.hide : sMain.show}</Small>
                  </Pressable>
                  <Pressable
                    accessibilityRole="button"
                    onPress={() => setRows(mainRows)}
                    style={styles.removeButton}
                  >
                    <Small style={styles.removeAllText}>{sMain.removeAll}</Small>
                  </Pressable>
                </View>
                {showOther ? otherRows.map(renderRow) : null}
              </View>
            ) : null}

            {errors?.ingredients ? (
              <Small style={styles.errorText}>{errors.ingredients}</Small>
            ) : null}

            {justAdded?.message &&
            value.ingredients.some((row) => row.key === justAdded.key && !row.amount.trim()) ? (
              <Banner kind="success">{justAdded.message}</Banner>
            ) : null}

            {pickerOpen ? (
              stockItems === null ? (
                <ActivityIndicator color={colours.primary} />
              ) : (
                <View style={styles.pickerPanel}>
                  <Body style={styles.pickerTitle}>{sd.pickIngredientTitle}</Body>
                  {pickable.length > SEARCH_ABOVE_ITEMS ? (
                    <TextField
                      label={sd.searchStockItems}
                      value={search}
                      onChangeText={setSearch}
                      clearable
                      placeholder={sd.searchStockItems}
                      left={<Icon name="search" size={16} colour={colours.muted} />}
                    />
                  ) : null}

                  {grouped.map(({ group, items }) => (
                    <View key={group} style={styles.groupBlock}>
                      {grouped.length > 1 ? <Small style={styles.groupLabel}>{group}</Small> : null}
                      <View style={styles.unitRow}>
                        {items.map((item) => (
                          <Pressable
                            key={item.id}
                            accessibilityRole="button"
                            onPress={() => addIngredientRow(item)}
                            style={styles.unitChip}
                          >
                            <Small style={styles.unitChipText}>
                              {item.shared ? `${item.name} \u00b7 ${s3.sharedTag}` : item.name}
                            </Small>
                          </Pressable>
                        ))}
                      </View>
                    </View>
                  ))}

                  {search.trim() && filtered.length === 0 ? (
                    <Small style={styles.introText}>{sd.notInYourList}</Small>
                  ) : null}

                  <Pressable
                    accessibilityRole="button"
                    onPress={() => {
                      if (!addingStockItem && search.trim() && !newItemDraft.name.trim()) {
                        setNewItemDraft((current) => ({ ...current, name: search.trim() }));
                      }
                      setAddingStockItem((current) => !current);
                    }}
                    style={styles.addNewButton}
                  >
                    <Small style={styles.addNewButtonText}>
                      {search.trim() && filtered.length === 0
                        ? sd.addTypedAsNew(search.trim())
                        : sd.addNewStockItem}
                    </Small>
                  </Pressable>

                  {addingStockItem ? (
                    <View style={styles.addNewPanel}>
                      <Body style={styles.addNewTitle}>{sd.addNewStockItemTitle}</Body>
                      {newItemError ? <Banner kind="error">{newItemError}</Banner> : null}
                      <StockItemForm
                        value={newItemDraft}
                        onChange={(patch) => {
                          if (patch.name !== undefined) {
                            setDuplicateItem(null);
                            setOldItemClash(null);
                            setNewItemFieldErrors((current) => ({ ...current, name: undefined }));
                          }
                          setNewItemDraft((current) => ({ ...current, ...patch }));
                        }}
                        errors={newItemFieldErrors}
                        businessType={businessType}
                      />
                      {oldItemClash ? (
                        <View style={styles.field}>
                          <Button
                            label={sd.useOldItem}
                            variant="outline"
                            onPress={useOldItem}
                            loading={savingNewItem}
                          />
                          <Button
                            label={sd.renameThisOne}
                            variant="outline"
                            onPress={() => {
                              setOldItemClash(null);
                              setNewItemFieldErrors({});
                            }}
                          />
                        </View>
                      ) : null}
                      {duplicateItem ? (
                        <Button
                          label={sd.useExistingItem}
                          variant="outline"
                          onPress={() => linkExistingItem(duplicateItem)}
                        />
                      ) : null}
                      <Button
                        label={s3.addItem}
                        variant="primary"
                        onPress={handleAddStockItem}
                        loading={savingNewItem}
                      />
                    </View>
                  ) : null}
                </View>
              )
            ) : (
              <>
                <Pressable
                  accessibilityRole="button"
                  onPress={() => setPickerOpen(true)}
                  style={styles.addNewButton}
                >
                  <Small style={styles.addNewButtonText}>{sd.addIngredient}</Small>
                </Pressable>
                {onSay ? (
                  <Pressable accessibilityRole="button" onPress={onSay} style={styles.addNewButton}>
                    <Small style={styles.addNewButtonText}>{strings.recipes.say.button}</Small>
                  </Pressable>
                ) : null}
              </>
            )}
          </View>

          {bases ? (
            <View style={styles.field}>
              <Small style={styles.sectionLabel}>{sd.basesLabel}</Small>
              <Small style={styles.introText}>{sd.basesHelp}</Small>

              {bases.length === 0 ? <Small style={styles.introText}>{sd.noBasesYet}</Small> : null}

              {value.bases.map((row) => {
                const base = row.baseId !== null ? basesById.get(row.baseId) : null;
                const unitLabel = base?.unit ?? 'g';
                const rawNote = baseRawEquivalentNote(base ?? null, row.amount);
                return (
                  <View key={row.key} style={styles.ingredientRow}>
                    <View style={styles.ingredientHead}>
                      <Body style={styles.ingredientName}>{base?.name ?? '—'}</Body>
                      <Pressable
                        accessibilityRole="button"
                        accessibilityLabel={`${sd.removeBase} ${base?.name ?? ''}`}
                        onPress={() => removeBaseRow(row.key)}
                        style={styles.removeButton}
                      >
                        <Icon name="delete" size={18} colour={colours.danger} />
                      </Pressable>
                    </View>
                    <TextField
                      label={`${sd.baseAmountLabel} (${unitLabel})`}
                      value={row.amount}
                      onChangeText={(amount) => updateBaseRow(row.key, { amount })}
                      placeholder={sd.amountPlaceholder}
                      keyboardType="decimal-pad"
                    />
                    {rawNote ? <Small style={styles.introText}>{rawNote}</Small> : null}
                  </View>
                );
              })}

              {basePickerOpen ? (
                <View style={styles.pickerPanel}>
                  <Body style={styles.pickerTitle}>{sd.pickBaseTitle}</Body>
                  <View style={styles.unitRow}>
                    {pickableBases.map((base) => (
                      <Pressable
                        key={base.id}
                        accessibilityRole="button"
                        onPress={() => addBaseRow(base)}
                        style={styles.unitChip}
                      >
                        <Small style={styles.unitChipText}>{base.name}</Small>
                      </Pressable>
                    ))}
                  </View>
                </View>
              ) : pickableBases.length > 0 ? (
                <Pressable
                  accessibilityRole="button"
                  onPress={() => setBasePickerOpen(true)}
                  style={styles.addNewButton}
                >
                  <Small style={styles.addNewButtonText}>{sd.addBase}</Small>
                </Pressable>
              ) : null}
            </View>
          ) : null}
        </>
      )}

      <View style={styles.field}>
        <TextField
          label={sd.groupLabel}
          value={value.group}
          onChangeText={(group) => onChange({ group })}
          placeholder={cfg.sellGroupPlaceholder}
          maxLength={40}
        />
        <View style={styles.unitRow}>
          {(existingGroups && existingGroups.length > 0 ? existingGroups : cfg.sellGroupSuggestions)
            .filter((group) => group.toLowerCase() !== value.group.trim().toLowerCase())
            .map((group) => (
              <Pressable
                key={group}
                accessibilityRole="button"
                onPress={() => onChange({ group })}
                style={styles.groupChip}
              >
                <Small style={styles.groupChipText}>{group}</Small>
              </Pressable>
            ))}
        </View>
      </View>

      <View style={styles.field}>
        <TextField
          label={sd.shortCodeLabel}
          value={value.shortCode}
          onChangeText={(shortCode) =>
            onChange({ shortCode: shortCode.replace(/[^a-zA-Z0-9]/g, '').slice(0, 6) })
          }
          hint={sd.shortCodeHint}
          error={errors?.shortCode}
          maxLength={6}
        />
      </View>

      <View style={styles.field}>
        <Small style={styles.sectionLabel}>{sd.foodTypeLabel}</Small>
        <View style={styles.unitRow}>
          {FOOD_TYPES.map((type) => (
            <Pressable
              key={type || 'none'}
              accessibilityRole="button"
              accessibilityState={{ selected: value.foodType === type }}
              onPress={() => onChange({ foodType: type })}
              style={[styles.groupChip, value.foodType === type ? styles.foodChipOn : null]}
            >
              <FoodMark type={type} />
              <Small
                style={[
                  styles.groupChipText,
                  value.foodType === type ? styles.foodChipTextOn : null,
                ]}
              >
                {sd.foodTypes[type]}
              </Small>
            </Pressable>
          ))}
        </View>
      </View>

      {showActive ? (
        <Toggle
          title={sd.activeToggle}
          value={value.active}
          onChange={(active) => onChange({ active })}
        />
      ) : null}

      <Button label={saveLabel} variant="primary" onPress={onSave} loading={saving} />
    </View>
  );
}

const styles = StyleSheet.create({
  costBox: {
    gap: spacing.xs,
    padding: spacing.md,
    borderRadius: radii.md,
    backgroundColor: colours.mint,
  },
  otherBox: {
    gap: spacing.sm,
    padding: spacing.md,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
  },
  otherToggle: {
    flex: 1,
    minHeight: 44,
    flexDirection: 'row',
    alignItems: 'center',
    gap: spacing.md,
  },
  linkText: { color: colours.primary, fontFamily: fonts.bodyExtraBold },
  removeAllText: { color: colours.danger, fontFamily: fonts.bodyExtraBold },
  field: {
    gap: spacing.sm,
    minWidth: 0,
    maxWidth: '100%',
  },
  stepRow: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  stepLabel: {
    color: colours.muted,
    fontFamily: fonts.bodyExtraBold,
  },
  skipLink: {
    color: colours.primary,
    fontFamily: fonts.bodyExtraBold,
  },
  sectionLabel: {
    fontFamily: fonts.bodyExtraBold,
  },
  introText: {
    color: colours.muted,
  },
  ingredientRow: {
    gap: spacing.xs,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    padding: spacing.md,
  },
  ingredientHead: {
    flexDirection: 'row',
    alignItems: 'center',
    justifyContent: 'space-between',
  },
  ingredientName: {
    fontFamily: fonts.bodyExtraBold,
  },
  removeButton: {
    width: MIN_TOUCH_TARGET,
    height: MIN_TOUCH_TARGET,
    alignItems: 'center',
    justifyContent: 'center',
  },
  unitRow: {
    flexDirection: 'row',
    flexWrap: 'wrap',
    gap: spacing.sm,
  },
  groupBlock: {
    gap: spacing.xs,
  },
  groupLabel: {
    color: colours.muted,
    fontFamily: fonts.bodyExtraBold,
  },
  unitChip: {
    minHeight: MIN_TOUCH_TARGET,
    paddingHorizontal: spacing.lg,
    justifyContent: 'center',
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.pill,
    backgroundColor: colours.card,
  },
  unitChipSelected: {
    borderColor: colours.primary,
    backgroundColor: colours.mint,
  },
  unitChipText: {
    color: colours.text,
  },
  unitChipTextSelected: {
    color: colours.text,
    fontFamily: fonts.bodyExtraBold,
  },
  groupChip: {
    minHeight: MIN_TOUCH_TARGET,
    paddingHorizontal: spacing.md,
    justifyContent: 'center',
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.pill,
    backgroundColor: colours.card,
  },
  foodChipOn: { backgroundColor: colours.primary, borderColor: colours.primary },
  foodChipTextOn: { color: colours.card },
  groupChipText: {
    color: colours.muted,
  },
  addNewButton: {
    alignSelf: 'flex-start',
    minHeight: MIN_TOUCH_TARGET,
    justifyContent: 'center',
  },
  addNewButtonText: {
    color: colours.primary,
    fontFamily: fonts.bodyExtraBold,
  },
  addNewPanel: {
    gap: spacing.sm,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    padding: spacing.md,
  },
  addNewTitle: {
    fontFamily: fonts.bodyExtraBold,
  },
  pickerPanel: {
    gap: spacing.sm,
    borderWidth: 2,
    borderColor: colours.mint,
    borderRadius: radii.md,
    padding: spacing.md,
  },
  pickerTitle: {
    fontFamily: fonts.bodyExtraBold,
  },
  errorText: {
    color: colours.danger,
    fontFamily: fonts.bodyExtraBold,
  },
});
