/** The unusual-value check on a count save: the server names every flagged item, the person is asked
 * about each in turn, and all the answers are sent together. Pure state steps, so the rules are
 * pinned by scripts/check_count_guard.mjs. */

export type GuardRound = { queue: number[]; confirmed: Set<number> };

/** A save came back flagging `flagged`: ask about the ones not answered yet. */
export function startRound(flagged: number[], confirmed: Set<number>): GuardRound {
  return { queue: flagged.filter((id) => !confirmed.has(id)), confirmed };
}

/** "Yes, that is right" for the item being asked about. `save` is true once every one is answered. */
export function confirmCurrent(round: GuardRound): GuardRound & { save: boolean } {
  if (round.queue.length === 0) return { ...round, save: false };
  const confirmed = new Set(round.confirmed);
  confirmed.add(round.queue[0]);
  const queue = round.queue.slice(1);
  return { queue, confirmed, save: queue.length === 0 };
}

/** "Let me fix it": back to the form, and none of this round's answers are kept — the next save asks
 * about every flagged item again. */
export function cancelRound(): GuardRound {
  return { queue: [], confirmed: new Set() };
}
