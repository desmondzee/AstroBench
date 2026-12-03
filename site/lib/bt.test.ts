import path from "node:path";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { bootstrapCI, bootstrapResamples, bradleyTerry, computeRatings, latestRatings, type Vote } from "./bt";
import { migrate, pgliteDb, type Db } from "./db";
import type { Manifest, Run, RunStatus } from "./manifest";

// The cron route uses the production `getDb()`; point it at the in-memory test database.
const state = vi.hoisted(() => ({ db: undefined as Db | undefined }));
vi.mock("./db", async (importOriginal) => {
  const actual = await importOriginal<typeof import("./db")>();
  return {
    ...actual,
    getDb: () => {
      if (!state.db) throw new Error("test db not ready");
      return state.db;
    },
  };
});

const FIXTURES = path.join(import.meta.dirname, "..", "test", "fixtures");

afterEach(() => {
  vi.unstubAllEnvs();
});

/** Deterministic PRNG (mulberry32) so simulations and bootstraps are reproducible. */
function seeded(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

const vote = (target: string, winner: string, loser: string, extra: Partial<Vote> = {}): Vote => ({
  target,
  modelLeft: winner,
  modelRight: loser,
  choice: "left",
  pool: "public",
  fast: false,
  ...extra,
});

/** `n` wins each way for every pair of `models` on `target`: everyone is exactly equal. */
function balanced(target: string, models: string[], n: number): Vote[] {
  const votes: Vote[] = [];
  for (let i = 0; i < models.length; i++) {
    for (let j = i + 1; j < models.length; j++) {
      for (let k = 0; k < n; k++) votes.push(vote(target, models[i], models[j]), vote(target, models[j], models[i]));
    }
  }
  return votes;
}

function manifestOf(models: string[], runs: [model: string, target: string, status: RunStatus][]): Manifest {
  const targets = [...new Set(runs.map(([, target]) => target))];
  return {
    targets: targets.map((slug) => ({ slug, name: slug, description: "", rawPreviews: [] })),
    models: models.map((slug) => ({ slug, label: slug, lab: "Lab", estCostUsd: 1, activeS: 60, exitStatus: "complete" })),
    runs: runs.map(
      ([model, target, status]): Run => ({
        model,
        target,
        status,
        display: "",
        raw: "",
        intermediates: [],
        notes: "",
        width: 0,
        height: 0,
      }),
    ),
    instructionMd: "",
    transcripts: {},
  };
}

const ratingOf = (rows: { model: string; rating: number }[], model: string) =>
  rows.find((row) => row.model === model)!.rating;

describe("bradleyTerry", () => {
  it("recovers known strengths from simulated votes", () => {
    const truth: Record<string, number> = { a: 1240, b: 1110, c: 1000, d: 890, e: 760 };
    const models = Object.keys(truth);
    const strength = (m: string) => 10 ** ((truth[m] - 1000) / 400);
    const rng = seeded(1);

    const wins = new Map<string, Map<string, number>>();
    for (let n = 0; n < 20000; n++) {
      const i = Math.floor(rng() * models.length);
      const j = (i + 1 + Math.floor(rng() * (models.length - 1))) % models.length;
      const [x, y] = [models[i], models[j]];
      const xWins = rng() < strength(x) / (strength(x) + strength(y));
      const [winner, loser] = xWins ? [x, y] : [y, x];
      const row = wins.get(winner) ?? new Map<string, number>();
      row.set(loser, (row.get(loser) ?? 0) + 1);
      wins.set(winner, row);
    }

    const ratings = bradleyTerry(wins, models);
    const ranked = [...ratings.entries()].sort((p, q) => q[1] - p[1]).map(([m]) => m);
    expect(ranked).toEqual(["a", "b", "c", "d", "e"]);
    for (const m of models) expect(Math.abs(ratings.get(m)! - truth[m])).toBeLessThanOrEqual(40);
    // Display scale is anchored on the geometric mean: ratings average to 1000.
    const mean = [...ratings.values()].reduce((s, r) => s + r, 0) / models.length;
    expect(mean).toBeCloseTo(1000, 6);
  });
});

describe("bootstrapCI", () => {
  it("equal models have overlapping CIs", () => {
    const rng = seeded(2);
    const votes: Vote[] = [];
    for (let n = 0; n < 300; n++) {
      votes.push(rng() < 0.5 ? vote("t", "x", "y") : vote("t", "y", "x"));
    }
    const ci = bootstrapCI(votes, ["x", "y"], seeded(3));
    const [xLo, xHi] = ci.get("x")!;
    const [yLo, yHi] = ci.get("y")!;
    expect(xLo).toBeLessThan(xHi);
    expect(yLo).toBeLessThan(yHi);
    expect(xLo).toBeLessThanOrEqual(yHi);
    expect(yLo).toBeLessThanOrEqual(xHi);
  });

  it("carries pseudo-losses unresampled into every resample", () => {
    // Real votes: a and b trade wins, and c beats a a few times. Pseudo-losses: c loses 3 to each of a, b.
    const real = [...balanced("t", ["a", "b"], 10), ...Array.from({ length: 4 }, () => vote("t", "c", "a"))];
    const pseudo = [...Array.from({ length: 3 }, () => vote("t", "a", "c")), ...Array.from({ length: 3 }, () => vote("t", "b", "c"))];

    const resamples = [...bootstrapResamples(real, pseudo, seeded(7))];
    expect(resamples).toHaveLength(200);
    const realWinsForC = new Set<number>();
    for (const resample of resamples) {
      expect(resample).toHaveLength(real.length + pseudo.length);
      // c never loses a real vote, so every loss of c is a pseudo-loss: always exactly 6.
      expect(resample.filter((v) => v.modelRight === "c").length).toBe(pseudo.length);
      expect(resample.slice(real.length)).toEqual(pseudo);
      realWinsForC.add(resample.filter((v) => v.modelLeft === "c").length);
    }
    // The real votes, by contrast, are genuinely resampled.
    expect(realWinsForC.size).toBeGreaterThan(1);
  });
});

describe("computeRatings", () => {
  it("pseudo-losses rank a DNF model below an equal model", () => {
    const models = ["a", "b", "c"];
    const manifest = manifestOf(models, [
      ["a", "t1", "pass"],
      ["b", "t1", "pass"],
      ["c", "t1", "pass"],
      ["a", "t2", "pass"],
      ["b", "t2", "pass"],
      ["c", "t2", "missing"],
    ]);
    // Every real comparison is a dead heat, so without pseudo-losses all three tie at 1000.
    const votes = [...balanced("t1", models, 5), ...balanced("t2", ["a", "b"], 5)];

    const payload = computeRatings(votes, manifest, seeded(4));
    const overall = payload.scopes.overall.all;
    expect(ratingOf(overall, "a")).toBeCloseTo(ratingOf(overall, "b"), 6);
    expect(ratingOf(overall, "c")).toBeLessThan(ratingOf(overall, "a") - 10);
    expect(overall.map((row) => row.model).at(-1)).toBe("c");
    // Pseudo-losses are not votes.
    expect(overall.find((row) => row.model === "c")!.votes).toBe(20);

    const t2 = payload.scopes.t2.all;
    expect(t2.find((row) => row.model === "c")).toMatchObject({ status: "dnf", votes: 0 });
    expect(ratingOf(t2, "c")).toBeLessThan(ratingOf(t2, "a"));
  });

  it("fast votes and skips are ignored", () => {
    const models = ["a", "b", "c"];
    const manifest = manifestOf(
      models,
      models.map((m): [string, string, RunStatus] => [m, "t", "pass"]),
    );
    const real = [...balanced("t", models, 3), vote("t", "a", "b"), vote("t", "a", "c")];
    const noise = [
      ...Array.from({ length: 50 }, () => vote("t", "c", "a", { fast: true })),
      ...Array.from({ length: 50 }, () => vote("t", "c", "b", { choice: "skip" })),
    ];

    const clean = computeRatings(real, manifest, seeded(5));
    const noisy = computeRatings([...noise, ...real], manifest, seeded(5));
    expect(noisy.scopes).toEqual(clean.scopes);
    expect(noisy.scopes.t.all.find((row) => row.model === "c")!.votes).toBe(13);
  });

  it("leaderboard rows include dnf and fail", async () => {
    vi.stubEnv("SITE_DATA_DIR", FIXTURES);
    const { getManifest } = await import("./manifest");
    const manifest = getManifest();
    const [opus, gpt, kimi] = ["claude-opus-5-5-medium", "gpt-6-2-sol-medium", "kimi-k3-1-pro-medium"];
    const votes = [
      vote("california", opus, gpt),
      vote("california", gpt, opus, { pool: "astro" }),
      vote("california", opus, gpt, { pool: "unknown" }),
    ];

    const payload = computeRatings(votes, manifest, seeded(6));
    expect(Object.keys(payload.scopes).sort()).toEqual(["california", "eagle", "overall"]);
    for (const scope of Object.values(payload.scopes)) {
      expect(Object.keys(scope).sort()).toEqual(["all", "astro", "public"]);
      for (const rows of Object.values(scope)) {
        expect(rows.map((row) => row.model).sort()).toEqual([opus, gpt, kimi].sort());
        for (const row of rows) expect(row.ci[0]).toBeLessThanOrEqual(row.ci[1]);
      }
    }

    const california = payload.scopes.california.all;
    expect(california.find((row) => row.model === kimi)?.status).toBe("fail");
    expect(california.find((row) => row.model === opus)?.status).toBeUndefined();
    expect(california.find((row) => row.model === opus)?.votes).toBe(3);
    expect(payload.scopes.california.astro.find((row) => row.model === opus)?.votes).toBe(1);
    expect(payload.scopes.california.public.find((row) => row.model === opus)?.votes).toBe(1);

    const eagle = payload.scopes.eagle.all;
    expect(eagle.find((row) => row.model === kimi)?.status).toBe("dnf");
    expect(eagle.find((row) => row.model === gpt)?.status).toBe("review");
    // Only Opus passed on Eagle, so it out-rates both pseudo-losers there.
    expect(eagle[0].model).toBe(opus);
    expect(new Date(payload.computedAt).toString()).not.toBe("Invalid Date");
  });
});

describe("cron route", () => {
  let db: Db;
  beforeEach(() => {
    vi.stubEnv("SITE_DATA_DIR", FIXTURES);
    vi.stubEnv("CRON_SECRET", "cron-test-secret");
  });
  beforeAll(async () => {
    db = await pgliteDb();
    await migrate(db);
    state.db = db;
  });
  afterAll(async () => {
    state.db = undefined;
    await db.close();
  });

  const cronRequest = (authorization?: string) =>
    new Request("http://localhost/api/cron/ratings", {
      headers: authorization ? { authorization } : {},
    });

  it("rejects requests without the cron secret", async () => {
    const { GET } = await import("../app/api/cron/ratings/route");
    expect((await GET(cronRequest())).status).toBe(401);
    expect((await GET(cronRequest("Bearer wrong"))).status).toBe(401);
    expect(await latestRatings(db)).toBeNull();
  });

  it("rejects every request when CRON_SECRET is unset", async () => {
    vi.stubEnv("CRON_SECRET", undefined);
    expect(process.env.CRON_SECRET).toBeUndefined();
    const { GET } = await import("../app/api/cron/ratings/route");
    expect((await GET(cronRequest("Bearer undefined"))).status).toBe(401);
    expect((await GET(cronRequest("Bearer "))).status).toBe(401);
    expect(await latestRatings(db)).toBeNull();
  });

  it("recomputes and stores ratings for the leaderboard", async () => {
    await db.query(
      `insert into votes (session_id, idx, target, model_left, model_right, choice, pool, fast, ip_hash)
       values ($1, 0, 'california', 'claude-opus-5-5-medium', 'gpt-6-2-sol-medium', 'left', 'astro', false, 'h'),
              ($1, 1, 'california', 'gpt-6-2-sol-medium', 'claude-opus-5-5-medium', 'skip', 'astro', false, 'h')`,
      ["00000000-0000-4000-8000-000000000001"],
    );
    const { GET } = await import("../app/api/cron/ratings/route");
    const res = await GET(cronRequest("Bearer cron-test-secret"));
    expect(res.status).toBe(200);

    const latest = await latestRatings(db);
    expect(latest).not.toBeNull();
    const opus = latest!.scopes.california.astro.find((row) => row.model === "claude-opus-5-5-medium");
    expect(opus?.votes).toBe(1);
    expect(latest!.scopes.california.public.every((row) => row.votes === 0)).toBe(true);
  });
});
