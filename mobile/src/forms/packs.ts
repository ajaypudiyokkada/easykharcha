/** "Bought in" for a stock item: loose (no pack — counted and bought straight in its own unit) or a
 * named pack (crate, box, case, carton, pack) that holds a set number of units. `loose` is only an
 * app-side choice: on the server a loose item simply has no pack size. */
export const LOOSE_PACK = 'loose';

/** The pack name to send to the server — never the app-only "loose" value. */
export function packNameToSave(packName: string): string {
  return !packName || packName === LOOSE_PACK ? 'pack' : packName;
}
