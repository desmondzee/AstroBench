import "server-only";
import { createHash, randomUUID } from "node:crypto";
import type { Db } from "./db";
import type { VoteIndex } from "./manifest";
import { pairKey, sampleSession, type Matchup } from "./sampling";

export const POOLS = ["astro", "public", "unknown"] as const;
export type Pool = (typeof POOLS)[number];

export const CHOICES = ["left", "right", "skip"] as const;
export type Choice = (typeof CHOICES)[number];

/** A vote this soon after its matchup was shown is stored with `fast=true` and not rated. */
export const FAST_VOTE_MS = 1500;
/** Votes allowed per ip_hash in any rolling hour. */
export const VOTES_PER_HOUR = 300;
/** Sessions an ip_hash may start in any rolling hour. */
export const SESSIONS_PER_HOUR = 60;
/** Matchup indexes are small; anything at or above this is rejected before touching the database. */
export const MAX_IDX = 64;

/** What the browser gets: opaque image ids and sizes only, never model names. */
export interface SessionPayload {
  id: string;
  matchups: { target: string; left: ImageRef; right: ImageRef }[];
}
interface ImageRef {
  id: string;
  w: number;
  h: number;
}

export interface VoteInput {
  sessionId: string;
  idx: number;
  choice: Choice;
}
export type VoteResult = "ok" | "duplicate" | "rate_limited" | "bad_request";

export interface Pick {
  target: string;
  /** For a skip this is simply the left model, and `otherModel` the right one. */
  chosenModel: string;
  otherModel: string;
  choice: Choice;
}
export interface Reveal {
  /** In matchup order. */
  picks: Pick[];
  /** The model picked most often (skips don't count); null if every matchup was skipped. */
  favourite: { model: string; count: number } | null;
}

const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export const isPool = (value: unknown): value is Pool => POOLS.includes(value as Pool);
export const isChoice = (value: unknown): value is Choice => CHOICES.includes(value as Choice);
export const isSessionId = (value: unknown): value is string => typeof value === "string" && UUID.test(value);
export const isIdx = (value: unknown): value is number =>
  Number.isInteger(value) && (value as number) >= 0 && (value as number) < MAX_IDX;

/** `sha256(ip + salt)` as hex. Raw IPs are never stored. */
export function hashIp(ip: string, salt: string): string {
  return createHash("sha256").update(ip + salt).digest("hex");
}

/** ip_hash for a request: first `x-forwarded-for` entry, salted with `IP_SALT`. */
export function requestIpHash(req: Request): string {
  const salt = process.env.IP_SALT;
  if (!salt) throw new Error("IP_SALT is not set");
  const ip = req.headers.get("x-forwarded-for")?.split(",")[0]?.trim() || "unknown";
  return hashIp(ip, salt);
}

/** Rated (non-skip, non-fast) votes per pair, keyed by `pairKey`. */
async function ratedPairCounts(db: Db): Promise<Map<string, number>> {
  const rows = await db.query<{ target: string; model_left: string; model_right: string; n: number }>(
    `select target, model_left, model_right, count(*)::int as n
     from votes where choice <> 'skip' and not fast
     group by target, model_left, model_right`,
  );
  const counts = new Map<string, number>();
  for (const row of rows) {
    const key = pairKey(row.target, row.model_left, row.model_right);
    counts.set(key, (counts.get(key) ?? 0) + row.n);
  }
  return counts;
}

/** Fisher-Yates shuffle in place. */
function shuffle<T>(items: T[], rng: () => number): T[] {
  for (let i = items.length - 1; i > 0; i--) {
    const j = Math.floor(rng() * (i + 1));
    [items[i], items[j]] = [items[j], items[i]];
  }
  return items;
}

/**
 * Start a session for `ipHash`, or "rate_limited" once it has started SESSIONS_PER_HOUR in the
 * last hour. Matchups are shuffled after sampling so a target's two matchups aren't adjacent by
 * construction.
 */
export async function createSession(
  db: Db,
  index: VoteIndex,
  pool: Pool,
  ipHash: string,
  rng: () => number,
): Promise<SessionPayload | "rate_limited"> {
  const recent = await db.query<{ n: number }>(
    "select count(*)::int as n from sessions where ip_hash = $1 and created_at > now() - interval '1 hour'",
    [ipHash],
  );
  if (recent[0].n >= SESSIONS_PER_HOUR) return "rate_limited";

  const matchups = shuffle(sampleSession(index, await ratedPairCounts(db), rng), rng);
  const id = randomUUID();
  await db.query(
    `insert into sessions (id, pool, ip_hash, matchups, shown_at)
     values ($1, $2, $3, $4::jsonb, array_fill(null::timestamptz, array[$5::int]))`,
    [id, pool, ipHash, JSON.stringify(matchups), matchups.length],
  );
  const ref = (imageId: string): ImageRef => ({ id: imageId, w: index[imageId].w, h: index[imageId].h });
  return {
    id,
    matchups: matchups.map((m) => ({ target: m.target, left: ref(m.leftId), right: ref(m.rightId) })),
  };
}

/** Record when matchup `idx` was first displayed. Repeats keep the first time. */
export async function markShown(db: Db, sessionId: string, idx: number, now: Date): Promise<"ok" | "bad_request"> {
  if (!isSessionId(sessionId) || !isIdx(idx)) return "bad_request";
  const rows = await db.query<{ n: number }>(
    "select jsonb_array_length(matchups)::int as n from sessions where id = $1",
    [sessionId],
  );
  if (rows.length === 0 || idx >= rows[0].n) return "bad_request";
  // Postgres arrays are 1-based.
  await db.query(
    "update sessions set shown_at[$2::int] = $3::timestamptz where id = $1 and shown_at[$2::int] is null",
    [sessionId, idx + 1, now.toISOString()],
  );
  return "ok";
}

export async function recordVote(
  db: Db,
  index: VoteIndex,
  vote: VoteInput,
  ipHash: string,
  now: Date,
): Promise<VoteResult> {
  const { sessionId, idx, choice } = vote;
  if (!isSessionId(sessionId) || !isIdx(idx) || !isChoice(choice)) return "bad_request";

  const sessions = await db.query<{ matchups: Matchup[]; pool: string; created_at: Date; shown: Date | null }>(
    "select matchups, pool, created_at, shown_at[$2::int] as shown from sessions where id = $1",
    [sessionId, idx + 1],
  );
  const session = sessions[0];
  if (!session || idx >= session.matchups.length) return "bad_request";
  const matchup = session.matchups[idx];
  const left = index[matchup.leftId];
  const right = index[matchup.rightId];
  if (!left || !right) return "bad_request";

  const existing = await db.query<{ last: Date | null; voted: boolean }>(
    `select max(voted_at) as last, bool_or(idx = $2) as voted from votes where session_id = $1`,
    [sessionId, idx],
  );
  if (existing[0]?.voted) return "duplicate";

  const recent = await db.query<{ n: number }>(
    "select count(*)::int as n from votes where ip_hash = $1 and voted_at > $2::timestamptz - interval '1 hour'",
    [ipHash, now.toISOString()],
  );
  if (recent[0].n >= VOTES_PER_HOUR) return "rate_limited";

  // Measure from whichever is later: this matchup being shown or the session's previous vote, so
  // marking every matchup shown up front can't defeat the rule. Fall back to session creation.
  const times = [session.shown, existing[0]?.last]
    .filter((t): t is Date => t != null)
    .map((t) => new Date(t).getTime());
  const reference = times.length ? Math.max(...times) : new Date(session.created_at).getTime();
  const fast = now.getTime() - reference < FAST_VOTE_MS;

  const inserted = await db.query(
    `insert into votes (session_id, idx, target, model_left, model_right, choice, pool, fast, ip_hash, voted_at)
     values ($1, $2, $3, $4, $5, $6, $7, $8, $9, $10::timestamptz)
     on conflict (session_id, idx) do nothing
     returning idx`,
    [sessionId, idx, matchup.target, left.model, right.model, choice, session.pool, fast, ipHash, now.toISOString()],
  );
  // A concurrent request for the same matchup won the race.
  return inserted.length === 1 ? "ok" : "duplicate";
}

/** Model names for a finished session; "incomplete" until every matchup has a vote (skips count). */
export async function reveal(db: Db, sessionId: string): Promise<Reveal | "incomplete" | "not_found"> {
  if (!isSessionId(sessionId)) return "not_found";
  const sessions = await db.query<{ n: number }>(
    "select jsonb_array_length(matchups)::int as n from sessions where id = $1",
    [sessionId],
  );
  if (sessions.length === 0) return "not_found";

  const votes = await db.query<{ target: string; model_left: string; model_right: string; choice: Choice }>(
    "select target, model_left, model_right, choice from votes where session_id = $1 order by idx",
    [sessionId],
  );
  if (votes.length < sessions[0].n) return "incomplete";

  const picks = votes.map((v): Pick => {
    const [chosenModel, otherModel] =
      v.choice === "right" ? [v.model_right, v.model_left] : [v.model_left, v.model_right];
    return { target: v.target, chosenModel, otherModel, choice: v.choice };
  });

  const tally = new Map<string, number>();
  let favourite: Reveal["favourite"] = null;
  for (const pick of picks) {
    if (pick.choice === "skip") continue;
    const count = (tally.get(pick.chosenModel) ?? 0) + 1;
    tally.set(pick.chosenModel, count);
    // Ties go to the model that reached the top count first.
    if (!favourite || count > favourite.count) favourite = { model: pick.chosenModel, count };
  }
  return { picks, favourite };
}

/** Parsed JSON object body, `{}` for an empty body, or null if it isn't a JSON object. */
export async function readJsonObject(req: Request): Promise<Record<string, unknown> | null> {
  const text = await req.text();
  if (text.trim() === "") return {};
  try {
    const value: unknown = JSON.parse(text);
    return value && typeof value === "object" && !Array.isArray(value) ? (value as Record<string, unknown>) : null;
  } catch {
    return null;
  }
}
