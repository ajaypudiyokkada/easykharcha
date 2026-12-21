import type { Evaluation, LineChoice, ReviewLine, ReviewState } from '../api/countReview';

export const UNIT_CHOICES = [
  'kg',
  'g',
  'L',
  'ml',
  'piece',
  'pack',
  'packet',
  'bottle',
  'can',
  'box',
  'dozen',
  'tray',
];
/** What the owner can answer to "what does PC mean on this sheet?" (and pick for one line). */
export const UNIT_ANSWERS = ['piece', 'pack', 'bottle', 'can', 'box', 'kg', 'g', 'L', 'ml'];
export const NEW_ITEM_UNITS = ['g', 'kg', 'ml', 'L', 'piece', 'pack', 'dozen'];
// Only units the server accepts for a stock item (its `Unit` choices).
export const NEW_ITEM_MORE_UNITS = ['tray', 'bottle', 'can', 'box', 'bag'];

export const emptyState = (): ReviewState => ({ choices: {}, listedTwice: {}, unitWords: {} });

/** What the evaluate endpoint is sent: one entry per line the owner has touched. A line with typed
 * edits but no decision yet is sent only when the server already treats it as matched (an edit
 * must not accept a suggestion by itself); the typed text stays on the client until then. */
export function toPayload(state: ReviewState, lines: ReviewLine[]) {
  const byId = new Map(lines.map((line) => [line.line_id, line]));
  const out: Record<string, unknown>[] = [];
  for (const [lineId, choice] of Object.entries(state.choices)) {
    const line = byId.get(lineId);
    if (!line) continue;
    let { decision, stockItemId } = choice;
    // A renamed line has no decision until the server has matched the new name: it is sent with the
    // name only (never accepting the old suggestion for it).
    const renamed = Boolean(choice.name) && !decision;
    if (!decision && !renamed) {
      if (line.match.status === 'matched' && line.match.stock_item_id !== null) {
        decision = 'item';
        stockItemId = line.match.stock_item_id;
      } else {
        continue;
      }
    }
    const entry: Record<string, unknown> = { line_id: lineId, ...(decision ? { decision } : {}) };
    if (choice.name) entry.name = choice.name;
    if (decision === 'item') entry.stock_item_id = stockItemId;
    if (decision === 'new_item') entry.new_item = choice.newItem;
    if (decision !== 'skip') {
      const quantity = choice.quantity?.trim();
      if (quantity && Number.isFinite(Number(quantity)) && Number(quantity) >= 0) {
        entry.quantity = quantity;
      }
      if (choice.unit) entry.unit = choice.unit;
      const pack = choice.packSize?.trim();
      if (pack && Number(pack) > 0) entry.pack_size_base_qty = pack;
    }
    out.push(entry);
  }
  return out;
}

export type Attention = 'choose' | 'fix' | 'name' | 'confirm' | null;

/** Does this line still block Continue? The server's states decide; this only reads them. */
export function attentionFor(
  line: ReviewLine,
  choice: LineChoice | undefined,
  listedTwice: ReviewState['listedTwice'],
): Attention {
  if (line.decision === 'skip' || line.decision === 'uncounted') return null;
  if (line.decision === null) return 'choose';
  if (line.unit_state !== 'ok') return 'fix';
  if (line.flags.includes('new_item_name_exists')) return 'name';
  if (line.flags.includes('unusual_quantity') && !choice?.confirmUnusual) return 'confirm';
  // Several lines on one item are simply added together; nothing to decide unless the owner wants
  // only the last one.
  void listedTwice;
  return null;
}

export function reviewTotals(evaluation: Evaluation, state: ReviewState) {
  let attention = 0;
  let counted = 0;
  for (const line of evaluation.lines) {
    if (attentionFor(line, state.choices[line.line_id], state.listedTwice) !== null) attention += 1;
    if (line.decision === 'item' || line.decision === 'new_item') counted += 1;
  }
  return { attention, counted };
}

export type LineGroup = 'check' | 'new' | 'matched' | 'skipped';

/** Which filter chip a line belongs under. */
export function groupOf(
  line: ReviewLine,
  choice: LineChoice | undefined,
  listedTwice: ReviewState['listedTwice'],
): LineGroup {
  if (line.decision === 'skip' || line.decision === 'uncounted') return 'skipped';
  if (line.decision === 'new_item') return 'new';
  if (line.decision === null) return line.match.status === 'new_item' ? 'new' : 'check';
  return attentionFor(line, choice, listedTwice) !== null ? 'check' : 'matched';
}

/** The unit a NEW stock item takes from its sheet line: what the sheet clearly said (kg, g, L, ml) or
 * what the owner answered for it. Null while the unit is still unclear: such a line is never added. */
export function newItemUnitFor(line: ReviewLine): string | null {
  if (line.suggested_new_item?.unit) return line.suggested_new_item.unit;
  if (line.unit_state === 'unit_not_clear' || line.unit_clear === false) {
    if (!line.unit_answered_by) return null;
  }
  const unit = line.unit_as_written;
  if (!unit) return null;
  return unit === 'packet' ? 'pack' : unit;
}

/** "pack" and "packet" are one answer. */
export const sameAnswer = (a: string | null | undefined, b: string) =>
  (a === 'packet' ? 'pack' : a) === (b === 'packet' ? 'pack' : b);

export function baseUnitOf(unit: string): string {
  if (unit === 'kg' || unit === 'g' || unit === 'tonne') return 'g';
  if (unit === 'L' || unit === 'ml') return 'ml';
  return unit;
}

/** The confirm body's `lines`: every sheet line once, built from the owner's decisions (the same
 * entries the evaluate calls used, plus the tick-boxes only confirm needs). The server checks them
 * all again; nothing here decides whether a line is fine. */
export function toConfirmLines(state: ReviewState, lines: ReviewLine[]) {
  const sent = new Map(toPayload(state, lines).map((entry) => [entry.line_id as string, entry]));
  return lines.map((line) => {
    const entry = sent.get(line.line_id);
    if (!entry) return { line_id: line.line_id, decision: 'skip' };
    const choice = state.choices[line.line_id];
    if (entry.decision === 'skip') return entry;
    if (!entry.decision && line.resolved_stock_item_id !== null) {
      // Renamed, and the server matched the new name to an item.
      entry.decision = 'item';
      entry.stock_item_id = line.resolved_stock_item_id;
    }
    return {
      ...entry,
      ...(choice?.remember === true ? { remember: true } : {}),
      ...(choice?.confirmUnusual ? { confirm_unusual: true } : {}),
      ...(choice?.updatePackSize ? { update_pack_size: true } : {}),
      ...(choice?.packRemember === false ? { remember_pack_size: false } : {}),
    };
  });
}

/** The owner's answer to each unit word, sent with every evaluate and the confirm. */
export const toUnitWords = (state: ReviewState) => state.unitWords;

/** The "this item is on the sheet twice" answers, in the shape confirm expects. */
export function toListedTwice(state: ReviewState) {
  return Object.entries(state.listedTwice).map(([itemId, mode]) => ({
    stock_item_id: Number(itemId),
    mode,
  }));
}
