/** Puts the categories in the Owner's saved order. Names in the saved list come first, in that order
 * (matched ignoring case); every other category keeps its incoming order, which is A to Z with
 * "Other" last. Popular is added separately and always stays first. */
export function orderCategories<T extends { title: string }>(
  categories: T[],
  saved: string[],
): T[] {
  const rank = new Map(saved.map((name, index) => [name.trim().toLowerCase(), index]));
  const rankOf = (c: T) => rank.get(c.title.trim().toLowerCase());
  const listed = categories
    .filter((c) => rankOf(c) !== undefined)
    .sort((a, b) => (rankOf(a) as number) - (rankOf(b) as number));
  const rest = categories.filter((c) => rankOf(c) === undefined);
  return [...listed, ...rest];
}
