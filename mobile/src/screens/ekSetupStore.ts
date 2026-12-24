/** Step EK-4c-1: the owner's edits across the EK setup screens (batches, best sellers, and the
 * steps still to come), kept in one place so each screen reads/writes the same draft instead of
 * passing state through route params. Survives a page refresh via `localStorage`/`SecureStore`
 * (same platform split as `menuScanDraft.ts`), wrapped in try/catch — the server result (re-fetched
 * via the EK setup GET) is always the source of truth if storage is unavailable or stale.
 *
 * `buildApplyPayload` shapes the draft into EK-4b's apply format (`ai/ek_apply.py`). This step only
 * owns the batches ("bases") and best-sellers steps, so `recipes` here only carries which dishes
 * were picked — a later step fills in each one's `main`/`others`/`bases` ingredient lines before
 * apply is actually called. */

import { Platform } from 'react-native';
import * as SecureStore from 'expo-secure-store';

import type {
  EkBase,
  EkBestSeller,
  EkDishRef,
  EkFamily,
  EkIngredient,
  EkSetupResult,
} from '../api/ekSetup';
import { convertEntryQuantity, unitFamily, type UnitStockItem } from '../units';

export type EkBaseLineDraft = {
  id: string;
  /** null while a freshly-typed line hasn't been resolved to an ingredient key yet. */
  ingredientKey: string | null;
  name: string;
  amount: string;
  entryUnit: string;
};

export type EkBaseUsedInDish = {
  dishId: number | null;
  name: string;
  portion: string;
};

export type EkBaseDraft = {
  key: string;
  name: string;
  kind: string;
  keep: boolean;
  formula: EkBaseLineDraft[];
  dishes: EkBaseUsedInDish[];
};

export type EkBestSellerDraft = {
  key: string;
  dishId: number | null;
  name: string;
  reason: string;
  selected: boolean;
};

export type EkRecipeIngredientDraft = {
  id: string;
  /** null while a freshly-typed line hasn't been resolved to an ingredient key yet. */
  ingredientKey: string | null;
  name: string;
  amount: string;
  entryUnit: string;
  /** Prep note for this recipe line only ("sliced") — never part of the stock item's name. */
  note?: string;
  /** What EK called it, when the line was linked to an item the business names differently. */
  writtenAs?: string;
  /** "Check this amount" — cleared as soon as the owner changes the amount. */
  checkAmount?: boolean;
};

export type EkFamilyBaseUseDraft = {
  /** null if the suggested base's name never matched one of this draft's own bases (shouldn't
   * normally happen — kept defensive the same way a formula line's ingredientKey can be null). */
  baseKey: string | null;
  name: string;
  amount: string;
  entryUnit: string;
};

export type EkFamilyMemberDraft = {
  dishId: number;
  name: string;
  main: EkRecipeIngredientDraft;
};

export type EkFamilyDraft = {
  key: string;
  name: string;
  /** Every family member EK found — the recipes screen only shows the ones still selected on the
   * best-sellers step (`EkSetupDraft.bestSellers`), looked up live by dishId. */
  members: EkFamilyMemberDraft[];
  basesUsed: EkFamilyBaseUseDraft[];
  otherIngredients: EkRecipeIngredientDraft[];
};

export type EkSetupDraft = {
  ingredients: EkIngredient[];
  bases: EkBaseDraft[];
  bestSellers: EkBestSellerDraft[];
  families: EkFamilyDraft[];
  dishesWithoutSuggestion: EkDishRef[];
  estimateNote: string;
  /** Names of ingredients that appeared twice in a dish and were merged into one line. */
  mergedNames?: string[];
  /** Which of this step's built screens (1 = batches, 2 = best sellers, 3 = recipes) the owner
   * was on — persisted so a page refresh resumes there instead of bouncing back to the first
   * screen. */
  step: 1 | 2 | 3;
};

function keyFor(businessId: number, scanId: number): string {
  return `easykharcha.ek_setup_draft.${businessId}.${scanId}`;
}

async function getItem(key: string): Promise<string | null> {
  if (Platform.OS === 'web') {
    return typeof localStorage === 'undefined' ? null : localStorage.getItem(key);
  }
  return SecureStore.getItemAsync(key);
}

async function setItem(key: string, value: string): Promise<void> {
  if (Platform.OS === 'web') {
    if (typeof localStorage !== 'undefined') localStorage.setItem(key, value);
    return;
  }
  await SecureStore.setItemAsync(key, value);
}

async function removeItem(key: string): Promise<void> {
  if (Platform.OS === 'web') {
    if (typeof localStorage !== 'undefined') localStorage.removeItem(key);
    return;
  }
  await SecureStore.deleteItemAsync(key);
}

/** Batches the owner removed: never suggested again for this business (names, lower case). */
export const ekRemovedBases = {
  async load(businessId: number): Promise<string[]> {
    try {
      const raw = await getItem(`easykharcha.ek_removed_bases.${businessId}`);
      return raw ? (JSON.parse(raw) as string[]) : [];
    } catch {
      return [];
    }
  },
  async set(businessId: number, name: string, removed: boolean): Promise<void> {
    try {
      const key = normaliseName(name);
      const current = (await ekRemovedBases.load(businessId)).filter((n) => n !== key);
      if (removed) current.push(key);
      await setItem(`easykharcha.ek_removed_bases.${businessId}`, JSON.stringify(current));
    } catch {
      // Best-effort only.
    }
  },
};

export const ekSetupDraftStorage = {
  async load(businessId: number, scanId: number): Promise<EkSetupDraft | null> {
    try {
      const raw = await getItem(keyFor(businessId, scanId));
      if (!raw) return null;
      return JSON.parse(raw) as EkSetupDraft;
    } catch {
      return null;
    }
  },
  async save(businessId: number, scanId: number, draft: EkSetupDraft): Promise<void> {
    try {
      await setItem(keyFor(businessId, scanId), JSON.stringify(draft));
    } catch {
      // Best-effort only — a re-fetch of the run itself is always available as a fallback.
    }
  },
  async clear(businessId: number, scanId: number): Promise<void> {
    try {
      await removeItem(keyFor(businessId, scanId));
    } catch {
      // Nothing to do — worst case a stale draft lingers until overwritten next time.
    }
  },
};

function appliedCoverageKeyFor(businessId: number): string {
  return `easykharcha.ek_setup_applied_coverage.${businessId}`;
}

/** Step EK-4c-2: a one-shot handoff for the recipe-coverage percent EK-4b's apply response
 * returns — Home's own "Recipes cover X% of your sales" banner otherwise only ever sees
 * CONFIRMED recipes (`reports/service.py`'s `_recipe_coverage_pct`), so a just-applied,
 * still-UNCONFIRMED batch wouldn't move it. Home reads this once right after a successful apply
 * and clears it, falling back to its normal live fetch every other time. */
export const ekAppliedCoverageStorage = {
  async save(businessId: number, pct: string): Promise<void> {
    try {
      await setItem(appliedCoverageKeyFor(businessId), pct);
    } catch {
      // Best-effort — Home's live fetch is always the fallback.
    }
  },
  async takeAndClear(businessId: number): Promise<string | null> {
    try {
      const key = appliedCoverageKeyFor(businessId);
      const value = await getItem(key);
      if (value != null) await removeItem(key);
      return value;
    } catch {
      return null;
    }
  },
};

let lineSeq = 0;
function nextLineId(): string {
  lineSeq += 1;
  return `ek-line-${Date.now()}-${lineSeq}`;
}

const SLUG_NON_WORD = /[^a-z0-9]+/g;

/** Mirrors `ai/ek_setup.py`'s `_slugify` closely enough for client-generated keys (a brand-new
 * ingredient/base the owner adds here) to never collide with the server's own slugs. */
export function slugify(text: string, used: Set<string>): string {
  const base =
    text
      .toLowerCase()
      .replace(SLUG_NON_WORD, '-')
      .replace(/^-+|-+$/g, '') || 'item';
  let slug = base;
  let suffix = 2;
  while (used.has(slug)) {
    slug = `${base}-${suffix}`;
    suffix += 1;
  }
  used.add(slug);
  return slug;
}

function normaliseName(name: string): string {
  return name.trim().toLowerCase();
}

/** `qty_display`/`portion_display` arrive as one display-formatted string (e.g. "150 g") — split
 * into QuantityInput's separate amount/entryUnit fields, same convention as a formula line's own
 * `display_qty`/`display_unit`. */
function splitDisplayQty(display: string): { amount: string; unit: string } {
  const [amount, ...rest] = display.trim().split(' ');
  return { amount: amount ?? '', unit: rest.join(' ') || 'g' };
}

/** Builds the initial draft from the EK setup run's own result — every line pre-filled with the
 * server's suggestion, nothing ticked off yet. */
export function draftFromResult(result: EkSetupResult): EkSetupDraft {
  const ingredients = [...result.ingredients];
  const ingredientByName = new Map(ingredients.map((ing) => [normaliseName(ing.name), ing]));
  const usedKeys = new Set(ingredients.map((ing) => ing.key));
  // A recipe line the AI named but left out of its own ingredient list still has to be sent, so it
  // becomes a brand-new ingredient here (create: true; the server links it to a same-named item).
  const keyFor = (name: string, displayUnit?: string): string | null => {
    if (!name.trim()) return null;
    const found = ingredientByName.get(normaliseName(name));
    if (found) return found.key;
    const unit = (displayUnit ?? '').toLowerCase();
    const family: 'g' | 'ml' | 'pieces' =
      unit === 'g' || unit === 'kg'
        ? 'g'
        : unit === 'ml' || unit === 'l'
          ? 'ml'
          : unit.startsWith('piece')
            ? 'pieces'
            : guessIngredientUnit(name).family;
    const added = {
      key: slugify(name, usedKeys),
      name: name.trim(),
      unit_family: family,
      low_stock_category: 'dry_staples',
      matched_item_id: null,
      used_in: [],
    } as unknown as EkSetupResult['ingredients'][number];
    ingredients.push(added);
    ingredientByName.set(normaliseName(name), added);
    return added.key;
  };

  const bases: EkBaseDraft[] = result.bases.map((base: EkBase) => ({
    key: base.key,
    name: base.name,
    kind: base.kind,
    keep: true,
    formula: base.per_1000_formula.map((line) => ({
      id: nextLineId(),
      ingredientKey: ingredientByName.get(normaliseName(line.name))?.key ?? null,
      name: line.name,
      amount: line.display_qty,
      entryUnit: line.display_unit,
    })),
    dishes: base.dishes.map((dish) => {
      const [amount] = dish.portion_display.split(' ');
      return { dishId: dish.dish_id, name: dish.name, portion: amount ?? '' };
    }),
  }));

  const bestSellers: EkBestSellerDraft[] = result.best_sellers.map((pick: EkBestSeller) => ({
    key: pick.key,
    dishId: pick.dish_id,
    name: pick.name,
    reason: pick.reason,
    selected: pick.preselected,
  }));

  const baseByName = new Map(bases.map((base) => [normaliseName(base.name), base]));
  const families: EkFamilyDraft[] = (result.families ?? []).map((family: EkFamily) => ({
    key: family.key,
    name: family.name,
    members: family.members
      .filter((member) => member.dish_id != null)
      .map((member) => {
        const { amount, unit } = splitDisplayQty(member.qty_display);
        return {
          dishId: member.dish_id as number,
          name: member.name,
          main: {
            id: nextLineId(),
            ingredientKey: keyFor(member.main_item, unit),
            name: member.main_item,
            amount,
            entryUnit: unit,
            note: member.main_note ?? '',
            writtenAs: member.main_written_as ?? '',
            checkAmount: member.check_amount ?? false,
          },
        };
      }),
    basesUsed: family.bases_used.map((use) => {
      const { amount, unit } = splitDisplayQty(use.portion_display);
      return {
        baseKey: baseByName.get(normaliseName(use.base))?.key ?? null,
        name: use.base,
        amount,
        entryUnit: unit,
      };
    }),
    otherIngredients: family.other_ingredients.map((line) => ({
      id: nextLineId(),
      ingredientKey: keyFor(line.name, line.display_unit),
      name: line.name,
      amount: line.display_qty,
      entryUnit: line.display_unit,
      note: line.note ?? '',
      writtenAs: line.written_as ?? '',
      checkAmount: line.check_amount ?? false,
    })),
  }));

  return mergeFamilyDuplicates({
    ingredients,
    bases,
    bestSellers,
    families,
    dishesWithoutSuggestion: result.dishes_without_suggestion,
    estimateNote: result.estimate_note,
    step: 1,
  });
}

function toNumber(text: string): number {
  return Number(String(text).replace(',', '.')) || 0;
}

/** One ingredient once per dish. A shared "other" line that is also a member's main item is folded
 * into that main item (amounts summed, main stays the main); an ingredient listed twice among the
 * other lines is merged too. Merged names are kept in `mergedNames` for the "Merged duplicate …" note. */
export function mergeFamilyDuplicates(draft: EkSetupDraft): EkSetupDraft {
  const merged = new Set(draft.mergedNames ?? []);
  const family_of = (key: string) =>
    draft.ingredients.find((ing) => ing.key === key)?.unit_family ?? 'g';
  const sum = (
    a: { amount: string; entryUnit: string },
    b: { amount: string; entryUnit: string },
    key: string,
  ) => {
    const stock = unitStockItemFor(family_of(key));
    const total =
      convertEntryQuantity(toNumber(a.amount), a.entryUnit, stock) +
      convertEntryQuantity(toNumber(b.amount), b.entryUnit, stock);
    return { amount: String(Math.round(total * 1000) / 1000), entryUnit: stock.unit };
  };

  const families = draft.families.map((family) => {
    let members = family.members;
    const others: typeof family.otherIngredients = [];
    for (const line of family.otherIngredients) {
      const key = line.ingredientKey;
      if (!key) {
        others.push(line);
        continue;
      }
      const isMain = members.some((m) => m.main.ingredientKey === key);
      if (isMain) {
        members = members.map((m) =>
          m.main.ingredientKey === key
            ? { ...m, main: { ...m.main, ...sum(m.main, line, key) } }
            : m,
        );
        merged.add(line.name);
        continue;
      }
      const same = others.findIndex((o) => o.ingredientKey === key);
      if (same >= 0) {
        others[same] = { ...others[same], ...sum(others[same], line, key) };
        merged.add(line.name);
        continue;
      }
      others.push(line);
    }
    return { ...family, members, otherIngredients: others };
  });
  return merged.size ? { ...draft, families, mergedNames: [...merged] } : { ...draft, families };
}

/** Lines in the dishes being set up that still have no amount — they block Continue. */
export function blankAmountLines(draft: EkSetupDraft): string[] {
  const selected = new Set(
    draft.bestSellers.filter((p) => p.selected && p.dishId != null).map((p) => p.dishId),
  );
  const names: string[] = [];
  for (const family of draft.families) {
    const members = family.members.filter((m) => selected.has(m.dishId));
    if (members.length === 0) continue;
    for (const m of members) {
      if (m.main.ingredientKey && toNumber(m.main.amount) <= 0) names.push(m.main.name);
    }
    for (const line of family.otherIngredients) {
      if (line.ingredientKey && toNumber(line.amount) <= 0) names.push(line.name);
    }
  }
  return [...new Set(names)];
}

export function setStep(draft: EkSetupDraft, step: 1 | 2 | 3): EkSetupDraft {
  return { ...draft, step };
}

export function bestSellerKeyForDish(draft: EkSetupDraft, dishId: number): string | undefined {
  return draft.bestSellers.find((pick) => pick.dishId === dishId)?.key;
}

/** The fake "stock item" QuantityInput/units.ts need, built from an ingredient's own storage unit
 * (`g`/`ml`/`pieces` — ai/matching.py's vocabulary, never stock/units.py's weight/volume/count
 * family name). No pack sizes exist yet for an EK-suggested ingredient. */
export function unitStockItemFor(unit: string): UnitStockItem {
  const resolved = unit || 'g';
  return { unit: resolved, unit_family: unitFamily(resolved), pack_size_base_qty: null };
}

/** A stock item the business already has (what the typed-name check looks at). */
export type ExistingStockItem = {
  id: number;
  name: string;
  unit_family: string;
  /** Turned-off items match too; applying the setup switches them back on. */
  active?: boolean;
};

function nameKey(name: string): string {
  return name.trim().replace(/\s+/g, ' ').toLowerCase();
}

const ML_WORDS =
  /\b(milk|water|oil|juice|syrup|cream|vinegar|sauce|soda|lassi|buttermilk|stock)\b/i;
const PIECE_WORDS =
  /\b(eggs?|buns?|breads?|pav|rotis?|naan|tortillas?|wraps?|patty|patties|slices?|cups?|cones?|lemons?|cans?|bottles?|packets?|boxes|box)\b/i;

/** The unit a typed-in new ingredient starts with, guessed from its name like the AI does:
 * milk -> ml, eggs/buns -> pieces, anything else grams. */
export function guessIngredientUnit(name: string): {
  family: 'g' | 'ml' | 'pieces';
  entry: string;
} {
  if (PIECE_WORDS.test(name)) return { family: 'pieces', entry: 'pieces' };
  if (ML_WORDS.test(name)) return { family: 'ml', entry: 'ml' };
  return { family: 'g', entry: 'g' };
}

const FAMILY_FROM_STOCK: Record<string, 'g' | 'ml' | 'pieces'> = {
  weight: 'g',
  volume: 'ml',
  count: 'pieces',
};

function entryFor(family: string): string {
  return family === 'pieces' ? 'pieces' : family === 'ml' ? 'ml' : 'g';
}

/** The name an already-existing ingredient (on the menu, or in the business's own stock) matches a
 * typed name to, or null. Case- and space-insensitive. Used for the live "Using your existing ..." hint. */
export function matchTypedIngredient(
  draft: EkSetupDraft,
  existingItems: ExistingStockItem[] | null | undefined,
  typed: string,
): string | null {
  const key = nameKey(typed);
  if (!key) return null;
  const inDraft = draft.ingredients.find((ing) => nameKey(ing.name) === key);
  if (inDraft) return inDraft.name;
  return (existingItems ?? []).find((item) => nameKey(item.name) === key)?.name ?? null;
}

/** Resolves a typed ingredient name: reuse a same-named ingredient already in the draft, link to a
 * same-named stock item the business already has (create: false), or add a brand-new one with a
 * unit guessed from its name. */
function resolveTypedIngredient(
  draft: EkSetupDraft,
  existingItems: ExistingStockItem[] | null | undefined,
  typed: string,
): {
  ingredients: EkSetupDraft['ingredients'];
  ingredientKey: string;
  name: string;
  entry: string;
} {
  const key = nameKey(typed);
  const inDraft = draft.ingredients.find((ing) => nameKey(ing.name) === key);
  if (inDraft) {
    return {
      ingredients: draft.ingredients,
      ingredientKey: inDraft.key,
      name: inDraft.name,
      entry: entryFor(inDraft.unit_family),
    };
  }
  const used = new Set(draft.ingredients.map((ing) => ing.key));
  const existing = (existingItems ?? []).find((item) => nameKey(item.name) === key);
  const guess = existing
    ? { family: FAMILY_FROM_STOCK[existing.unit_family] ?? 'g', entry: '' }
    : guessIngredientUnit(typed);
  const ingredientKey = slugify(existing ? existing.name : typed, used);
  const name = existing ? existing.name : typed.trim();
  return {
    ingredients: [
      ...draft.ingredients,
      {
        key: ingredientKey,
        name,
        unit_family: guess.family,
        low_stock_category: 'dry_staples',
        matched_item_id: existing ? existing.id : null,
        used_in: [],
      },
    ],
    ingredientKey,
    name,
    entry: entryFor(guess.family),
  };
}

/** A batch only matters when at least one ticked dish uses it. A batch the owner added by hand (no
 * dishes listed) always counts. */
export function baseIsUsed(draft: EkSetupDraft, base: EkBaseDraft): boolean {
  if (base.dishes.length === 0) return true;
  const selected = new Set(
    draft.bestSellers.filter((p) => p.selected && p.dishId != null).map((p) => p.dishId),
  );
  return base.dishes.some((dish) => dish.dishId != null && selected.has(dish.dishId));
}

export function toggleBaseKeep(draft: EkSetupDraft, baseKey: string): EkSetupDraft {
  return {
    ...draft,
    bases: draft.bases.map((base) => (base.key === baseKey ? { ...base, keep: !base.keep } : base)),
  };
}

export function updateBaseLine(
  draft: EkSetupDraft,
  baseKey: string,
  lineId: string,
  patch: Partial<Pick<EkBaseLineDraft, 'amount' | 'entryUnit'>>,
): EkSetupDraft {
  return {
    ...draft,
    bases: draft.bases.map((base) =>
      base.key !== baseKey
        ? base
        : {
            ...base,
            formula: base.formula.map((line) =>
              line.id === lineId ? { ...line, ...patch } : line,
            ),
          },
    ),
  };
}

export function removeBaseLine(draft: EkSetupDraft, baseKey: string, lineId: string): EkSetupDraft {
  return {
    ...draft,
    bases: draft.bases.map((base) =>
      base.key !== baseKey
        ? base
        : { ...base, formula: base.formula.filter((line) => line.id !== lineId) },
    ),
  };
}

/** Adds a line from an ingredient already found on the menu (`ingredientKey` set) or a brand-new
 * typed name (`ingredientKey` null, `newName` set — a fresh ingredient is created in the draft too,
 * defaulting to grams, so it has a key to add further lines against right away). */
export function addBaseLine(
  draft: EkSetupDraft,
  baseKey: string,
  pick: { ingredientKey: string } | { newName: string },
  existingItems?: ExistingStockItem[] | null,
): EkSetupDraft {
  let ingredients = draft.ingredients;
  let ingredientKey: string;
  let name: string;
  let entry = 'g';

  if ('ingredientKey' in pick) {
    const existing = ingredients.find((ing) => ing.key === pick.ingredientKey);
    ingredientKey = pick.ingredientKey;
    name = existing?.name ?? pick.ingredientKey;
  } else {
    const resolved = resolveTypedIngredient(draft, existingItems, pick.newName);
    ingredients = resolved.ingredients;
    ingredientKey = resolved.ingredientKey;
    name = resolved.name;
    entry = resolved.entry;
  }

  return {
    ...draft,
    ingredients,
    bases: draft.bases.map((base) =>
      base.key !== baseKey
        ? base
        : {
            ...base,
            formula: [
              ...base.formula,
              { id: nextLineId(), ingredientKey, name, amount: '', entryUnit: entry },
            ],
          },
    ),
  };
}

export function addCustomBase(draft: EkSetupDraft, name: string): EkSetupDraft {
  const used = new Set(draft.bases.map((base) => base.key));
  const key = slugify(name, used);
  const base: EkBaseDraft = {
    key,
    name: name.trim(),
    kind: '',
    keep: true,
    formula: [],
    dishes: [],
  };
  return { ...draft, bases: [...draft.bases, base] };
}

export function addUsedInDish(
  draft: EkSetupDraft,
  baseKey: string,
  dish: { dishId: number; name: string },
): EkSetupDraft {
  return {
    ...draft,
    bases: draft.bases.map((base) =>
      base.key !== baseKey
        ? base
        : {
            ...base,
            dishes: [...base.dishes, { dishId: dish.dishId, name: dish.name, portion: '' }],
          },
    ),
  };
}

export function removeUsedInDish(
  draft: EkSetupDraft,
  baseKey: string,
  dishId: number,
): EkSetupDraft {
  return {
    ...draft,
    bases: draft.bases.map((base) =>
      base.key !== baseKey
        ? base
        : { ...base, dishes: base.dishes.filter((dish) => dish.dishId !== dishId) },
    ),
  };
}

export function updateUsedInPortion(
  draft: EkSetupDraft,
  baseKey: string,
  dishId: number,
  portion: string,
): EkSetupDraft {
  return {
    ...draft,
    bases: draft.bases.map((base) =>
      base.key !== baseKey
        ? base
        : {
            ...base,
            dishes: base.dishes.map((dish) =>
              dish.dishId === dishId ? { ...dish, portion } : dish,
            ),
          },
    ),
  };
}

export function toggleBestSeller(draft: EkSetupDraft, key: string): EkSetupDraft {
  return {
    ...draft,
    bestSellers: draft.bestSellers.map((pick) =>
      pick.key === key ? { ...pick, selected: !pick.selected } : pick,
    ),
  };
}

export function addBestSeller(
  draft: EkSetupDraft,
  dish: { dishId: number; name: string },
): EkSetupDraft {
  if (draft.bestSellers.some((pick) => pick.dishId === dish.dishId)) return draft;
  const used = new Set(draft.bestSellers.map((pick) => pick.key));
  const key = slugify(dish.name, used);
  return {
    ...draft,
    bestSellers: [
      ...draft.bestSellers,
      { key, dishId: dish.dishId, name: dish.name, reason: '', selected: true },
    ],
  };
}

/** Changing an amount answers the "Check this amount" flag. */
function clearCheck(patch: { amount?: string }): { checkAmount?: boolean } {
  return 'amount' in patch ? { checkAmount: false } : {};
}

export function updateFamilyMainQty(
  draft: EkSetupDraft,
  familyKey: string,
  dishId: number,
  patch: Partial<Pick<EkRecipeIngredientDraft, 'amount' | 'entryUnit'>>,
): EkSetupDraft {
  return {
    ...draft,
    families: draft.families.map((family) =>
      family.key !== familyKey
        ? family
        : {
            ...family,
            members: family.members.map((member) =>
              member.dishId === dishId
                ? { ...member, main: { ...member.main, ...patch, ...clearCheck(patch) } }
                : member,
            ),
          },
    ),
  };
}

export function updateFamilyBaseUse(
  draft: EkSetupDraft,
  familyKey: string,
  baseKey: string,
  patch: Partial<Pick<EkFamilyBaseUseDraft, 'amount' | 'entryUnit'>>,
): EkSetupDraft {
  return {
    ...draft,
    families: draft.families.map((family) =>
      family.key !== familyKey
        ? family
        : {
            ...family,
            basesUsed: family.basesUsed.map((use) =>
              use.baseKey === baseKey ? { ...use, ...patch } : use,
            ),
          },
    ),
  };
}

export function updateFamilyOtherLine(
  draft: EkSetupDraft,
  familyKey: string,
  lineId: string,
  patch: Partial<Pick<EkRecipeIngredientDraft, 'amount' | 'entryUnit'>>,
): EkSetupDraft {
  return {
    ...draft,
    families: draft.families.map((family) =>
      family.key !== familyKey
        ? family
        : {
            ...family,
            otherIngredients: family.otherIngredients.map((line) =>
              line.id === lineId ? { ...line, ...patch, ...clearCheck(patch) } : line,
            ),
          },
    ),
  };
}

export function removeFamilyOtherLine(
  draft: EkSetupDraft,
  familyKey: string,
  lineId: string,
): EkSetupDraft {
  return {
    ...draft,
    families: draft.families.map((family) =>
      family.key !== familyKey
        ? family
        : {
            ...family,
            otherIngredients: family.otherIngredients.filter((line) => line.id !== lineId),
          },
    ),
  };
}

/** Adds an "other ingredients" line from an ingredient already found on the menu (`ingredientKey`
 * set) or a brand-new typed name (`ingredientKey` null, `newName` set) — same resolution rule as
 * `addBaseLine`. */
export function addFamilyOtherLine(
  draft: EkSetupDraft,
  familyKey: string,
  pick: { ingredientKey: string } | { newName: string },
  existingItems?: ExistingStockItem[] | null,
): EkSetupDraft {
  let ingredients = draft.ingredients;
  let ingredientKey: string;
  let name: string;
  let entry = 'g';

  if ('ingredientKey' in pick) {
    const existing = ingredients.find((ing) => ing.key === pick.ingredientKey);
    ingredientKey = pick.ingredientKey;
    name = existing?.name ?? pick.ingredientKey;
  } else {
    const resolved = resolveTypedIngredient(draft, existingItems, pick.newName);
    ingredients = resolved.ingredients;
    ingredientKey = resolved.ingredientKey;
    name = resolved.name;
    entry = resolved.entry;
  }

  return {
    ...draft,
    ingredients,
    families: draft.families.map((family) =>
      family.key !== familyKey
        ? family
        : {
            ...family,
            otherIngredients: [
              ...family.otherIngredients,
              { id: nextLineId(), ingredientKey, name, amount: '', entryUnit: entry },
            ],
          },
    ),
  };
}

/** Sets (or replaces) a dish's main item from a typed name — the "+ Add main item" link on a dish
 * the AI gave no main item for. Same name resolution as the other typed-in ingredients. */
export function setFamilyMain(
  draft: EkSetupDraft,
  familyKey: string,
  dishId: number,
  typedName: string,
  existingItems?: ExistingStockItem[] | null,
): EkSetupDraft {
  const resolved = resolveTypedIngredient(draft, existingItems, typedName);
  return mergeFamilyDuplicates({
    ...draft,
    ingredients: resolved.ingredients,
    families: draft.families.map((family) =>
      family.key !== familyKey
        ? family
        : {
            ...family,
            members: family.members.map((member) =>
              member.dishId !== dishId
                ? member
                : {
                    ...member,
                    main: {
                      ...member.main,
                      ingredientKey: resolved.ingredientKey,
                      name: resolved.name,
                      entryUnit: resolved.entry,
                    },
                  },
            ),
          },
    ),
  });
}

export type EkApplyPayload = {
  ingredients: {
    key: string;
    name: string;
    create: boolean;
    existing_item_id?: number;
    unit_family: string;
    low_stock_category: string;
  }[];
  bases: {
    key: string;
    name: string;
    keep: boolean;
    formula: { ingredient_key: string; qty_base_units: string }[];
  }[];
  recipes: {
    dish_id: number | null;
    selected: boolean;
    main?: { ingredient_key: string; qty: string; note?: string };
    others?: { ingredient_key: string; qty: string; note?: string }[];
    bases?: { base_key: string; qty_per_portion: string }[];
  }[];
};

/** Shapes the draft into EK-4b's apply format (`ai/ek_apply.py`'s `apply_ek_setup`). Only
 * ingredients a kept base's formula or a selected recipe's main/other lines actually use are
 * included, matching rule A server-side; a recipe's `bases` only ever names a still-kept base
 * (rule B — the server drops any other base_key gracefully, this just avoids sending one). */
export function buildApplyPayload(draft: EkSetupDraft): EkApplyPayload {
  const ingredientsByKey = new Map(draft.ingredients.map((ing) => [ing.key, ing]));

  const keptBases = draft.bases.filter((base) => base.keep && baseIsUsed(draft, base));
  const keptBaseKeys = new Set(keptBases.map((base) => base.key));
  const usedIngredientKeys = new Set<string>();
  for (const base of keptBases) {
    for (const line of base.formula) {
      if (line.ingredientKey) usedIngredientKeys.add(line.ingredientKey);
    }
  }

  const baseWeightItem = unitStockItemFor('g');
  const recipes = draft.bestSellers
    .filter((pick) => pick.selected)
    .map((pick) => {
      const family = draft.families.find((f) =>
        f.members.some((member) => member.dishId === pick.dishId),
      );
      const member = family?.members.find((m) => m.dishId === pick.dishId);
      if (!family || !member) {
        return { dish_id: pick.dishId, selected: true };
      }

      // The main item is optional: a dish without one still sends its other lines and bases.
      let main: { ingredient_key: string; qty: string; note?: string } | undefined;
      if (member.main.ingredientKey) {
        usedIngredientKeys.add(member.main.ingredientKey);
        const mainIng = ingredientsByKey.get(member.main.ingredientKey);
        const mainStockItem = unitStockItemFor(mainIng?.unit_family ?? 'g');
        const mainAmount = Number(member.main.amount.replace(',', '.')) || 0;
        main = {
          ingredient_key: member.main.ingredientKey,
          qty: String(convertEntryQuantity(mainAmount, member.main.entryUnit, mainStockItem)),
          ...(member.main.note ? { note: member.main.note } : {}),
        };
      }

      const bases = family.basesUsed
        .filter((use): use is typeof use & { baseKey: string } =>
          Boolean(use.baseKey && keptBaseKeys.has(use.baseKey)),
        )
        .map((use) => {
          const amount = Number(use.amount.replace(',', '.')) || 0;
          return {
            base_key: use.baseKey,
            qty_per_portion: String(convertEntryQuantity(amount, use.entryUnit, baseWeightItem)),
          };
        });

      const others = family.otherIngredients
        .filter((line): line is EkRecipeIngredientDraft & { ingredientKey: string } =>
          Boolean(line.ingredientKey),
        )
        .map((line) => {
          usedIngredientKeys.add(line.ingredientKey);
          const ing = ingredientsByKey.get(line.ingredientKey);
          const stockItem = unitStockItemFor(ing?.unit_family ?? 'g');
          const amount = Number(line.amount.replace(',', '.')) || 0;
          return {
            ingredient_key: line.ingredientKey,
            qty: String(convertEntryQuantity(amount, line.entryUnit, stockItem)),
            ...(line.note ? { note: line.note } : {}),
          };
        });

      if (!main && bases.length === 0 && others.length === 0) {
        return { dish_id: pick.dishId, selected: true };
      }
      return { dish_id: pick.dishId, selected: true, ...(main ? { main } : {}), bases, others };
    });

  const ingredients = [...usedIngredientKeys].map((key) => {
    const ing = ingredientsByKey.get(key);
    const payload: EkApplyPayload['ingredients'][number] = {
      key,
      name: ing?.name ?? key,
      create: !ing?.matched_item_id,
      unit_family: ing?.unit_family ?? 'g',
      low_stock_category: ing?.low_stock_category ?? '',
    };
    if (ing?.matched_item_id) payload.existing_item_id = ing.matched_item_id;
    return payload;
  });

  const bases = keptBases.map((base) => ({
    key: base.key,
    name: base.name,
    keep: true,
    formula: base.formula
      .filter((line): line is EkBaseLineDraft & { ingredientKey: string } =>
        Boolean(line.ingredientKey),
      )
      .map((line) => {
        const ing = ingredientsByKey.get(line.ingredientKey);
        const stockItem = unitStockItemFor(ing?.unit_family ?? 'g');
        const amount = Number(line.amount.replace(',', '.')) || 0;
        const baseUnits = convertEntryQuantity(amount, line.entryUnit, stockItem);
        return { ingredient_key: line.ingredientKey, qty_base_units: String(baseUnits) };
      }),
  }));

  return { ingredients, bases, recipes };
}
