import type { Db } from "./db";
import type { Manifest, RunStatus } from "./manifest";
import type { Choice, Pool } from "./sessions";

/** One stored vote, as far as ratings care. */
export interface Vote {
  target: string;
  modelLeft: string;
  modelRight: string;
  choice: Choice;
  pool: Pool;
  fast: boolean;
}

export type RowStatus = "fail" | "dnf" | "review";

export interface Row {
  model: string;
  rating: number;
  /** 95% bootstrap interval, in display rating units. */
  ci: [number, number];
  /** Real rated votes involving the model in this scope and pool (pseudo-losses excluded). */
  votes: number;
  /** Set on per-target rows when the model has no passing image for that target. */
  status?: RowStatus;
}

export const RATING_POOLS = ["all", "astro", "public"] as const;
export type RatingPool = (typeof RATING_POOLS)[number];

export interface RatingsPayload {
  /** `"overall"` or a target slug -> pool -> rows, best first. */
  scopes: Record<string, Record<RatingPool, Row[]>>;
  /** ISO timestamp. */
  computedAt: string;
}

export const BOOTSTRAP_SAMPLES = 200;

/** Winner -> loser -> number of wins. */
type Wins = Map<string, Map<string, number>>;

/**
 * Weak regulariser: every model gets this many virtual wins and as many virtual losses against a
 * fixed reference of strength 1. It keeps ratings finite when a model has only losses (a DNF on a
 * target's own leaderboard) or no games at all, and is negligible once real votes come in.
 */
const PRIOR_GAMES = 0.5;
const TOLERANCE = 1e-10;

/**
 * Bradley-Terry strengths by MM iterations (Hunter 2004), returned as display ratings:
 * `1000 + 400·log10(strength / geometric_mean(strength))`. Wins involving models outside
 * `models` are ignored.
 */
export function bradleyTerry(wins: Wins, models: string[], iters = 500): Map<string, number> {
  const index = new Map(models.map((m, i) => [m, i]));
  const m = models.length;
  const winCount = new Array<number>(m).fill(PRIOR_GAMES);
  const games: number[][] = models.map(() => new Array<number>(m).fill(0));
  for (const [winner, row] of wins) {
    const i = index.get(winner);
    if (i === undefined) continue;
    for (const [loser, count] of row) {
      const j = index.get(loser);
      if (j === undefined || j === i) continue;
      winCount[i] += count;
      games[i][j] += count;
      games[j][i] += count;
    }
  }

  let strength = new Array<number>(m).fill(1);
  for (let iter = 0; iter < iters; iter++) {
    let maxChange = 0;
    const next = strength.map((s, i) => {
      let denom = (2 * PRIOR_GAMES) / (s + 1);
      for (let j = 0; j < m; j++) if (games[i][j]) denom += games[i][j] / (s + strength[j]);
      const updated = winCount[i] / denom;
      maxChange = Math.max(maxChange, Math.abs(Math.log(updated / s)));
      return updated;
    });
    strength = next;
    if (maxChange < TOLERANCE) break;
  }

  const logMean = strength.reduce((sum, s) => sum + Math.log10(s), 0) / Math.max(m, 1);
  return new Map(models.map((model, i) => [model, 1000 + 400 * (Math.log10(strength[i]) - logMean)]));
}

/** Votes that count towards ratings: not too fast, and not "can't decide". */
const isRated = (vote: Vote) => !vote.fast && vote.choice !== "skip";

function tally(votes: Vote[]): Wins {
  const wins: Wins = new Map();
  for (const vote of votes) {
    if (!isRated(vote)) continue;
    const [winner, loser] =
      vote.choice === "left" ? [vote.modelLeft, vote.modelRight] : [vote.modelRight, vote.modelLeft];
    const row = wins.get(winner) ?? new Map<string, number>();
    row.set(loser, (row.get(loser) ?? 0) + 1);
    wins.set(winner, row);
  }
  return wins;
}

/** Linear-interpolated quantile of an ascending array. */
function quantile(sorted: number[], q: number): number {
  const pos = (sorted.length - 1) * q;
  const lo = Math.floor(pos);
  const hi = Math.ceil(pos);
  return sorted[lo] + (sorted[hi] - sorted[lo]) * (pos - lo);
}

/**
 * Bootstrap resamples: `n` draws with replacement from the rated `votes`, each with every `fixed`
 * vote appended unresampled. Pseudo-losses go in `fixed`: they are a rule, not votes, so every
 * resample carries exactly the same ones.
 */
export function* bootstrapResamples(
  votes: Vote[],
  fixed: Vote[],
  rng: () => number,
  n = BOOTSTRAP_SAMPLES,
): Generator<Vote[]> {
  const rated = votes.filter(isRated);
  for (let b = 0; b < n; b++) {
    const resample = Array.from({ length: rated.length }, () => rated[Math.floor(rng() * rated.length)]);
    yield [...resample, ...fixed];
  }
}

/**
 * 95% intervals for each model's display rating from `n` bootstrap resamples of the rated votes,
 * with `fixed` (pseudo-loss) votes added unresampled to each.
 */
export function bootstrapCI(
  votes: Vote[],
  models: string[],
  rng: () => number,
  n = BOOTSTRAP_SAMPLES,
  fixed: Vote[] = [],
): Map<string, [number, number]> {
  const samples = new Map(models.map((m) => [m, [] as number[]]));
  for (const resample of bootstrapResamples(votes, fixed, rng, n)) {
    for (const [model, rating] of bradleyTerry(tally(resample), models)) samples.get(model)!.push(rating);
  }
  return new Map(
    models.map((model) => {
      const sorted = samples.get(model)!.sort((x, y) => x - y);
      return [model, [quantile(sorted, 0.025), quantile(sorted, 0.975)]];
    }),
  );
}

function rowStatus(status: RunStatus | undefined): RowStatus | undefined {
  switch (status) {
    case "pass":
      return undefined;
    case "fail":
      return "fail";
    case "review":
      return "review";
    default:
      return "dnf"; // missing, bad_format, or no run recorded at all
  }
}

function median(values: number[]): number {
  const sorted = [...values].sort((x, y) => x - y);
  const mid = sorted.length >> 1;
  return sorted.length % 2 ? sorted[mid] : (sorted[mid - 1] + sorted[mid]) / 2;
}

/**
 * Pseudo-votes for one target: every model without a passing image loses `k` times to every model
 * with one, where `k` is the median number of rated votes per pair of passing models (minimum 1).
 */
function pseudoLosses(target: string, passing: string[], failing: string[], rated: Vote[]): Vote[] {
  if (!passing.length || !failing.length) return [];
  const perPair = new Map<string, number>();
  for (const vote of rated) {
    const key = [vote.modelLeft, vote.modelRight].sort().join("|");
    perPair.set(key, (perPair.get(key) ?? 0) + 1);
  }
  const counts: number[] = [];
  for (let i = 0; i < passing.length; i++) {
    for (let j = i + 1; j < passing.length; j++) {
      counts.push(perPair.get([passing[i], passing[j]].sort().join("|")) ?? 0);
    }
  }
  const k = Math.max(1, Math.round(counts.length ? median(counts) : 0));

  const votes: Vote[] = [];
  for (const winner of passing) {
    for (const loser of failing) {
      for (let n = 0; n < k; n++) {
        votes.push({ target, modelLeft: winner, modelRight: loser, choice: "left", pool: "unknown", fast: false });
      }
    }
  }
  return votes;
}

function rows(real: Vote[], pseudo: Vote[], models: string[], rng: () => number, status: Map<string, RowStatus>): Row[] {
  const ratings = bradleyTerry(tally([...real, ...pseudo]), models);
  const ci = bootstrapCI(real, models, rng, BOOTSTRAP_SAMPLES, pseudo);
  const voteCount = new Map(models.map((m) => [m, 0]));
  for (const vote of real) {
    for (const model of [vote.modelLeft, vote.modelRight]) {
      if (voteCount.has(model)) voteCount.set(model, voteCount.get(model)! + 1);
    }
  }
  return models
    .map((model): Row => {
      const row: Row = { model, rating: ratings.get(model)!, ci: ci.get(model)!, votes: voteCount.get(model)! };
      const s = status.get(model);
      if (s) row.status = s;
      return row;
    })
    .sort((x, y) => y.rating - x.rating || x.model.localeCompare(y.model));
}

/**
 * Ratings for the leaderboard: overall and per target, each for all voters, astrophotographers
 * and the public. Fast votes and skips are dropped; models without a passing image on a target
 * take pseudo-losses there (spec §6).
 */
export function computeRatings(votes: Vote[], manifest: Manifest, rng: () => number = Math.random): RatingsPayload {
  const models = manifest.models.map((m) => m.slug);
  const known = new Set(models);
  const rated = votes.filter((v) => isRated(v) && known.has(v.modelLeft) && known.has(v.modelRight));

  const runStatus = new Map(manifest.runs.map((run) => [`${run.model}|${run.target}`, run.status]));
  const statusByTarget = new Map(
    manifest.targets.map((target) => {
      const statuses = new Map<string, RowStatus>();
      for (const model of models) {
        const s = rowStatus(runStatus.get(`${model}|${target.slug}`));
        if (s) statuses.set(model, s);
      }
      return [target.slug, statuses];
    }),
  );

  const scopes: RatingsPayload["scopes"] = {};
  const overall = {} as Record<RatingPool, Row[]>;
  for (const pool of RATING_POOLS) {
    const inPool = pool === "all" ? rated : rated.filter((v) => v.pool === pool);
    const overallPseudo: Vote[] = [];
    for (const target of manifest.targets) {
      const statuses = statusByTarget.get(target.slug)!;
      const real = inPool.filter((v) => v.target === target.slug);
      const pseudo = pseudoLosses(
        target.slug,
        models.filter((m) => !statuses.has(m)),
        models.filter((m) => statuses.has(m)),
        real,
      );
      overallPseudo.push(...pseudo);
      scopes[target.slug] ??= {} as Record<RatingPool, Row[]>;
      scopes[target.slug][pool] = rows(real, pseudo, models, rng, statuses);
    }
    overall[pool] = rows(inPool, overallPseudo, models, rng, new Map());
  }
  scopes.overall = overall;
  return { scopes, computedAt: new Date().toISOString() };
}

export async function storeRatings(db: Db, payload: RatingsPayload): Promise<void> {
  await db.query("insert into ratings (computed_at, payload) values ($1, $2::jsonb)", [
    payload.computedAt,
    JSON.stringify(payload),
  ]);
}

/** The most recently computed ratings, or null before the first cron run. */
export async function latestRatings(db: Db): Promise<RatingsPayload | null> {
  const [row] = await db.query<{ payload: RatingsPayload }>(
    "select payload from ratings order by computed_at desc limit 1",
  );
  return row?.payload ?? null;
}

/** All votes, in the shape `computeRatings` takes. */
export async function loadVotes(db: Db): Promise<Vote[]> {
  return db.query<Vote>(
    `select target, model_left as "modelLeft", model_right as "modelRight", choice, pool, fast from votes`,
  );
}
