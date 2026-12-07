import type { SellItem } from '../api/stock';
import { searchRank } from '../invoices/AddItemSheet';

/** First letters of each word: "Chicken Bbq" -> "cb". */
export function wordInitials(name: string): string {
  return name
    .toLowerCase()
    .split(/[^a-z0-9]+/)
    .filter(Boolean)
    .map((word) => word.charAt(0))
    .join('');
}

/** Matches by name text AND by word initials ("cb" finds Chicken Bbq). Initials matches come first,
 * then the name matches in the same order as the Add item sheet; ties keep alphabetical order. */
export function tapSearch(items: SellItem[], query: string): SellItem[] {
  const q = query.trim().toLowerCase();
  if (!q) return [];
  const ranked: { item: SellItem; rank: number }[] = [];
  for (const item of items) {
    const initials = q.length >= 2 && wordInitials(item.name).startsWith(q);
    const text = searchRank(item.name, q);
    if (initials) ranked.push({ item, rank: -1 });
    else if (text !== null) ranked.push({ item, rank: text });
  }
  ranked.sort((a, b) => a.rank - b.rank || a.item.name.localeCompare(b.item.name));
  return ranked.map((r) => r.item);
}
