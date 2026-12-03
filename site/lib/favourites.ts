interface PickLike {
  chosenModel: string;
  choice: "left" | "right" | "skip";
}

/**
 * The model(s) picked most often in a session, skips ignored. Ties list every tied model in the
 * order each was first picked. Null when every matchup was skipped.
 */
export function favourites(picks: PickLike[]): { models: string[]; count: number } | null {
  const tally = new Map<string, number>();
  for (const pick of picks) {
    if (pick.choice !== "skip") tally.set(pick.chosenModel, (tally.get(pick.chosenModel) ?? 0) + 1);
  }
  if (tally.size === 0) return null;
  const count = Math.max(...tally.values());
  return { models: [...tally].filter(([, n]) => n === count).map(([model]) => model), count };
}
