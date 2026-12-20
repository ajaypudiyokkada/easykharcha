/** The one place a count and its noun are joined: plural(1, "dish", "dishes") is "1 dish",
 * plural(2, "dish", "dishes") is "2 dishes". `many` defaults to `one` plus "s". */
export function plural(count: number | string, one: string, many?: string): string {
  return `${count} ${pluralWord(count, one, many)}`;
}

/** Just the noun, for a sentence that places the number itself. */
export function pluralWord(count: number | string, one: string, many?: string): string {
  return Number(count) === 1 ? one : (many ?? `${one}s`);
}
