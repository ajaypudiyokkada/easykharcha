import { MAX_MAIN_ITEMS, splitMainItems } from './mainItems';

/** One line of a dish as the grid sees it. */
export type GridLine = { stockId: number; name: string; consumable: boolean; cost: number | null };
export type GridDish = { id: number; lines: GridLine[] };

export const MAX_GRID_COLUMNS = 12;

/** The recipe grid's columns: only items that are a MAIN item (one of the three costliest lines, the
 * same rule as the card and the editor) in at least one visible dish, most used first, at most 12.
 * Items the owner added with "+ Add column" always stay, after those. Everything else on a recipe is
 * still there, just not a column, and is kept when the grid saves. */
export function gridColumnIds(dishes: GridDish[], added: number[] = []): number[] {
  const uses = new Map<number, { n: number; name: string }>();
  for (const dish of dishes) {
    const { main } = splitMainItems(
      dish.lines.map((line) => ({ row: line, consumable: line.consumable, cost: line.cost })),
      MAX_MAIN_ITEMS,
    );
    for (const line of main) {
      const entry = uses.get(line.stockId) ?? { n: 0, name: line.name };
      entry.n += 1;
      uses.set(line.stockId, entry);
    }
  }
  const auto = [...uses.entries()]
    .sort(([, a], [, b]) => b.n - a.n || a.name.localeCompare(b.name))
    .slice(0, MAX_GRID_COLUMNS)
    .map(([id]) => id);
  return [...auto, ...added.filter((id) => !auto.includes(id))];
}
