/** Step F-b: what a Home count row (opening or closing) should say, decided in one place so the label
 * can never keep saying "due by 11:00 am" once that time has passed. The server's own state is kept:
 * `late` is "past the deadline and still not counted". A business's very first count has no deadline
 * (`state` stays `due` however late it is, the existing rule), so it gets its own neutral phase
 * instead of a "missed" it can never be. */
export type CountPhase = 'done' | 'skipped' | 'locked' | 'missed' | 'notDoneYet' | 'due';

export function countPhase(
  state: 'done' | 'skipped' | 'locked' | 'late' | 'due',
  dueIso: string,
  isFirstCount: boolean,
  nowMs: number,
): CountPhase {
  if (state === 'done') return 'done';
  if (state === 'skipped') return 'skipped';
  if (state === 'locked') return 'locked';
  if (state === 'late') return 'missed';
  // `due` past its time can only be a first count (no deadline): do not quote a time that has gone.
  if (isFirstCount && nowMs > Date.parse(dueIso)) return 'notDoneYet';
  return 'due';
}
