import type { VoteIndex } from "./manifest";

/** One blind comparison: two vote image ids of the same target, already in display order. */
export interface Matchup {
  target: string;
  leftId: string;
  rightId: string;
}

export const MATCHUPS_PER_SESSION = 8;
export const MAX_MATCHUPS_PER_TARGET = 2;

/** Order-independent key for a model pair on a target: `target|modelA|modelB`, models sorted. */
export function pairKey(target: string, modelA: string, modelB: string): string {
  const [a, b] = modelA < modelB ? [modelA, modelB] : [modelB, modelA];
  return `${target}|${a}|${b}`;
}

/**
 * Pick up to `n` matchups for a session. Least-voted pairs come first (ties broken randomly),
 * each target appears at most twice, and left/right is randomised. Only ids from `index` are used,
 * so targets with fewer than two vote images never appear. Returns fewer than `n` if there
 * aren't enough pairs.
 */
export function sampleSession(
  index: VoteIndex,
  pairCounts: Map<string, number>,
  rng: () => number,
  n = MATCHUPS_PER_SESSION,
): Matchup[] {
  const idsByTarget = new Map<string, string[]>();
  for (const [id, image] of Object.entries(index)) {
    const ids = idsByTarget.get(image.target) ?? [];
    ids.push(id);
    idsByTarget.set(image.target, ids);
  }

  const candidates: { target: string; a: string; b: string; count: number; tiebreak: number }[] = [];
  for (const [target, ids] of idsByTarget) {
    for (let i = 0; i < ids.length; i++) {
      for (let j = i + 1; j < ids.length; j++) {
        const [a, b] = [ids[i], ids[j]];
        if (index[a].model === index[b].model) continue;
        const count = pairCounts.get(pairKey(target, index[a].model, index[b].model)) ?? 0;
        candidates.push({ target, a, b, count, tiebreak: rng() });
      }
    }
  }
  candidates.sort((x, y) => x.count - y.count || x.tiebreak - y.tiebreak);

  const perTarget = new Map<string, number>();
  const matchups: Matchup[] = [];
  for (const { target, a, b } of candidates) {
    if (matchups.length >= n) break;
    const used = perTarget.get(target) ?? 0;
    if (used >= MAX_MATCHUPS_PER_TARGET) continue;
    perTarget.set(target, used + 1);
    const swap = rng() < 0.5;
    matchups.push({ target, leftId: swap ? b : a, rightId: swap ? a : b });
  }
  return matchups;
}
