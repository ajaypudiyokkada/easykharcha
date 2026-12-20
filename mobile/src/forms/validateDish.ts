import { strings } from '../strings';
import { LOOSE_PACK } from './packs';
import { parseDecimalInput } from '../units';
import { findDuplicateName } from './groupItems';
import { validateRequiredNumber } from './validateNumber';
import type { DishDraft, DishFieldErrors, DishRowErrors } from './DishRecipeForm';

const sd = strings.dishForm;

const MAX_INGREDIENT_QTY = 100000;

/**
 * The dish form's own validation (Step 22a) — shared by the manual "Add a dish" create and edit
 * sheets, and by Step 22a2's onboarding dish form. Mirrors validateStockItem.ts's split:
 * client-side first for a fast, friendly message; the server re-checks everything regardless.
 */
/** The "sell as bought" version: name and price as for a dish, then the unit (unless linked to an
 * existing stock item), an optional pack size and an optional buying price. */
export function validateBoughtDraft(
  draft: DishDraft,
  existingItems: { name: string }[],
): DishFieldErrors {
  const errors = validateDishDraft(draft, existingItems, true);
  delete errors.ingredients;
  delete errors.rows;
  if (draft.linkStockItemId === null && !draft.unit)
    errors.unit = strings.addItem.errors.unitRequired;
  const pack = draft.packSize.trim();
  if (!pack && draft.packName !== LOOSE_PACK) {
    errors.packSize = strings.addItem.packSizeNeeded(draft.packName);
  }
  if (pack) {
    const value = parseDecimalInput(pack);
    if (value === null || value <= 0) errors.packSize = strings.addItem.errors.packSizeInvalid;
  }
  const buying = draft.buyingPrice.trim();
  if (buying) {
    const value = parseDecimalInput(buying);
    if (value === null || value < 0) errors.buyingPrice = strings.addItem.errors.buyingPriceInvalid;
  }
  return errors;
}

export function validateDishDraft(
  draft: DishDraft,
  existingItems: { name: string }[],
  /** An existing item that has no recipe yet can be edited (for example its short code) without one. */
  recipeOptional = false,
): DishFieldErrors {
  const errors: DishFieldErrors = {};

  const name = draft.name.trim();
  if (!name) {
    errors.name = sd.errors.nameRequired;
  } else if (name.length > 120) {
    errors.name = sd.errors.nameTooLong;
  } else {
    const dup = findDuplicateName(existingItems, name);
    if (dup) errors.name = sd.errors.duplicateName(dup.name);
  }

  const priceCheck = validateRequiredNumber(draft.sellingPrice);
  if (priceCheck === 'required') errors.price = sd.errors.priceRequired;
  else if (priceCheck === 'invalid') errors.price = sd.errors.invalidNumber;
  else if (priceCheck === 'negative') errors.price = sd.errors.negativeNumber;

  // Step 42b1c1: a dish needs at least one real line total — a direct ingredient or a batch
  // recipe ("base") — not necessarily both.
  const hasAnyBase = draft.bases.some((row) => row.baseId !== null && row.amount.trim());
  if (draft.ingredients.length === 0 && !hasAnyBase) {
    if (recipeOptional) return errors;
    errors.ingredients = sd.errors.ingredientsRequired;
    return errors;
  }
  if (draft.ingredients.length === 0) {
    return errors;
  }

  const rows: Record<string, DishRowErrors> = {};
  const seenStockItemIds = new Set<number>();
  for (const row of draft.ingredients) {
    const rowErrors: DishRowErrors = {};
    if (row.stockItemId === null) {
      rowErrors.stockItem = sd.errors.rowStockItemRequired;
    } else if (seenStockItemIds.has(row.stockItemId)) {
      rowErrors.stockItem = sd.errors.rowDuplicate;
    } else {
      seenStockItemIds.add(row.stockItemId);
    }

    const amount = parseDecimalInput(row.amount);
    if (!row.amount.trim()) {
      rowErrors.amount = sd.errors.rowAmountRequired;
    } else if (amount === null) {
      rowErrors.amount = sd.errors.invalidNumber;
    } else if (amount === 0) {
      rowErrors.amount = sd.errors.rowAmountPositive;
    } else if (amount > MAX_INGREDIENT_QTY) {
      rowErrors.amount = sd.errors.rowAmountTooLarge;
    }

    if (Object.keys(rowErrors).length > 0) rows[row.key] = rowErrors;
  }

  if (Object.keys(rows).length > 0) {
    errors.ingredients = sd.errors.fixRows;
    errors.rows = rows;
  }

  return errors;
}
