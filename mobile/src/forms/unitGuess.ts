import type { UnitValue } from '../constants/units';

/** The one shared group list for stock items (Setup UX step 1). A business's own groups are added
 * to these wherever a group is picked. */
export const STOCK_GROUPS = [
  'Dairy',
  'Vegetables',
  'Meat & eggs',
  'Beverages',
  'Groceries & dry goods',
  'Packaging',
] as const;

const COUNT_WORDS =
  /\b(coke|cola|pepsi|sprite|fanta|thums|soda|juice|water|bottle|bottled|can|canned|chips|biscuit|biscuits|packet|packaged|chocolate|ice ?cream|cup|cups|lassi|buttermilk)\b/i;

const GROUP_WORDS: [RegExp, (typeof STOCK_GROUPS)[number]][] = [
  [
    /\b(coke|cola|pepsi|sprite|fanta|soda|juice|water|tea|coffee|lassi|drink|drinks|beverage)\b/i,
    'Beverages',
  ],
  [/\b(milk|curd|paneer|cheese|butter|ghee|cream|yogurt|yoghurt)\b/i, 'Dairy'],
  [/\b(chicken|mutton|fish|prawn|egg|eggs|beef|pork|meat)\b/i, 'Meat & eggs'],
  [
    /\b(onion|tomato|potato|carrot|cabbage|chilli|chili|garlic|ginger|spinach|vegetable|capsicum)\b/i,
    'Vegetables',
  ],
  [
    /\b(cover|covers|box|boxes|tissue|foil|container|containers|carry ?bag|straw|napkin)\b/i,
    'Packaging',
  ],
  [
    /\b(rice|atta|flour|dal|oil|sugar|salt|spice|masala|chips|biscuit|biscuits|noodles)\b/i,
    'Groceries & dry goods',
  ],
];

/** A best guess at the unit from the item's name and group: packaged drinks and snacks count as
 * pieces, everything else stays on the default. Returns null when there is no guess. */
export function guessUnit(name: string, group: string): UnitValue | null {
  const text = `${name} ${group}`.trim();
  if (!text) return null;
  if (/\bcans?\b/i.test(text)) return 'can';
  if (/\bbottles?\b/i.test(text)) return 'bottle';
  if (/\b(packet|packets)\b/i.test(text)) return 'packet';
  return COUNT_WORDS.test(text) ? 'piece' : null;
}

/** A best guess at the stock group from the item's name, or '' when there is none. */
export function guessStockGroup(name: string): string {
  const text = name.trim();
  if (!text) return '';
  for (const [pattern, group] of GROUP_WORDS) {
    if (pattern.test(text)) return group;
  }
  return '';
}

/** The groups to offer: the shared list first, then the business's own, no duplicates. */
export function stockGroupChoices(own: string[] | undefined): string[] {
  const seen = new Set<string>();
  const out: string[] = [];
  for (const group of [...STOCK_GROUPS, ...(own ?? [])]) {
    const key = group.trim().toLowerCase();
    if (!key || seen.has(key)) continue;
    seen.add(key);
    out.push(group.trim());
  }
  return out;
}
