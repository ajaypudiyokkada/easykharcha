/** The table last chosen on New order, remembered only while the app stays open (a plain variable:
 * a reload or a new day starts clean, by design). */
let lastTableId: number | null = null;

export function getSessionTable(): number | null {
  return lastTableId;
}

export function setSessionTable(id: number | null): void {
  lastTableId = id;
}
