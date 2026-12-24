/** R1/R3 "main items": a dish shows at most three lines as its main items — the three that cost the
 * most — and everything else (cheaper lines, kitchen consumables) is tucked under "Other items".
 * Nothing is deleted by this: the other lines stay on the recipe, and still count in usage and the
 * gap, until the owner taps Remove all. Pure, so scripts/check_main_items.mjs can pin it. */

export const MAX_MAIN_ITEMS = 3;

export type SplitInput<T> = {
  row: T;
  /** A kitchen consumable: never a main item. */
  consumable: boolean;
  /** quantity x latest (or usual) price; null when the price or the amount is not known yet. */
  cost: number | null;
  /** A line just added and not filled in yet: stays visible so it never vanishes while it is typed. */
  fresh?: boolean;
};

export type Split<T> = { main: T[]; other: T[] };

/** The three costliest non-consumable lines are the main items. Priced lines rank by cost; lines with
 * no price rank after them in the order they came (the order the AI or the owner gave). The result
 * keeps the lines' own order, so the list does not shuffle while an amount is edited. */
export function splitMainItems<T>(rows: SplitInput<T>[], max = MAX_MAIN_ITEMS): Split<T> {
  const candidates = rows
    .map((entry, index) => ({ ...entry, index }))
    .filter((entry) => !entry.consumable);
  const pinned = candidates.filter((entry) => entry.fresh);
  const ranked = candidates
    .filter((entry) => !entry.fresh)
    .sort((a, b) => {
      if (a.cost !== null && b.cost !== null) return b.cost - a.cost || a.index - b.index;
      if (a.cost !== null) return -1;
      if (b.cost !== null) return 1;
      return a.index - b.index;
    });
  const slots = Math.max(0, max - pinned.length);
  const chosen = new Set([...pinned, ...ranked.slice(0, slots)].map((entry) => entry.index));
  return {
    main: rows.filter((_, index) => chosen.has(index)).map((entry) => entry.row),
    other: rows.filter((_, index) => !chosen.has(index)).map((entry) => entry.row),
  };
}
