import { describe, expect, it } from "vitest";
import type { VoteIndex } from "./manifest";
import { pairKey, sampleSession } from "./sampling";

/** Small deterministic PRNG so sampling tests are reproducible. */
function mulberry32(seed: number): () => number {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

/** One image per (model, target); ids are opaque-looking and unrelated to the slugs. */
function makeIndex(targets: string[], models: string[]): VoteIndex {
  const index: VoteIndex = {};
  let n = 0;
  for (const target of targets) {
    for (const model of models) {
      index[`id${String(n++).padStart(4, "0")}`] = { model, target, w: 2560, h: 1440 };
    }
  }
  return index;
}

const keyOf = (index: VoteIndex, m: { target: string; leftId: string; rightId: string }) =>
  pairKey(m.target, index[m.leftId].model, index[m.rightId].model);

describe("sampleSession", () => {
  it("prefers least-voted pairs", () => {
    const targets = ["t0", "t1", "t2", "t3", "t4", "t5", "t6", "t7"];
    const index = makeIndex(targets, ["a", "b", "c"]);
    const counts = new Map<string, number>();
    for (const t of targets) {
      counts.set(pairKey(t, "a", "b"), 10);
      counts.set(pairKey(t, "a", "c"), 10);
      counts.set(pairKey(t, "b", "c"), 10);
    }
    // Eight never-voted pairs, two per target on t0..t3.
    const fresh = new Set<string>();
    for (const t of ["t0", "t1", "t2", "t3"]) {
      for (const [x, y] of [
        ["b", "a"],
        ["c", "a"],
      ]) {
        counts.set(pairKey(t, x, y), 0);
        fresh.add(pairKey(t, x, y));
      }
    }

    for (let seed = 1; seed <= 20; seed++) {
      const session = sampleSession(index, counts, mulberry32(seed));
      expect(session).toHaveLength(8);
      expect(new Set(session.map((m) => keyOf(index, m)))).toEqual(fresh);
    }
  });

  it("orders least-voted pairs first and treats missing counts as zero", () => {
    const index = makeIndex(["t0", "t1", "t2", "t3", "t4"], ["a", "b"]);
    const counts = new Map([
      [pairKey("t0", "a", "b"), 3],
      [pairKey("t1", "a", "b"), 1],
      [pairKey("t2", "a", "b"), 2],
      [pairKey("t3", "a", "b"), 5],
    ]);
    const session = sampleSession(index, counts, mulberry32(7));
    expect(session.map((m) => m.target)).toEqual(["t4", "t1", "t2", "t0", "t3"]);
  });

  it("at most two per target", () => {
    // 3 targets x 5 models = 30 pairs, but only 6 matchups fit the per-target cap.
    const index = makeIndex(["t0", "t1", "t2"], ["a", "b", "c", "d", "e"]);
    for (let seed = 1; seed <= 50; seed++) {
      const session = sampleSession(index, new Map(), mulberry32(seed));
      expect(session).toHaveLength(6);
      const perTarget = new Map<string, number>();
      for (const m of session) perTarget.set(m.target, (perTarget.get(m.target) ?? 0) + 1);
      for (const count of perTarget.values()) expect(count).toBeLessThanOrEqual(2);
      // No pair is repeated within a session.
      expect(new Set(session.map((m) => keyOf(index, m))).size).toBe(session.length);
    }
  });

  it("returns at most n matchups", () => {
    const index = makeIndex(["t0", "t1", "t2", "t3", "t4", "t5", "t6", "t7", "t8"], ["a", "b", "c"]);
    expect(sampleSession(index, new Map(), mulberry32(1))).toHaveLength(8);
    expect(sampleSession(index, new Map(), mulberry32(1), 3)).toHaveLength(3);
  });

  it("sampler excludes non-pass images", () => {
    // The vote index only ever holds pass images; the sampler must use its ids verbatim.
    const index = makeIndex(["t0", "t1", "t2", "t3"], ["a", "b", "c"]);
    for (let seed = 1; seed <= 20; seed++) {
      for (const m of sampleSession(index, new Map(), mulberry32(seed))) {
        expect(index[m.leftId]).toBeDefined();
        expect(index[m.rightId]).toBeDefined();
        expect(index[m.leftId].target).toBe(m.target);
        expect(index[m.rightId].target).toBe(m.target);
        expect(index[m.leftId].model).not.toBe(index[m.rightId].model);
      }
    }
  });

  it("sampler skips targets with <2 passing", () => {
    const index: VoteIndex = {
      ...makeIndex(["t0"], ["a", "b"]),
      solo1: { model: "a", target: "solo", w: 100, h: 100 },
    };
    for (let seed = 1; seed <= 20; seed++) {
      const session = sampleSession(index, new Map(), mulberry32(seed));
      expect(session).toHaveLength(1);
      expect(session[0].target).toBe("t0");
    }
    expect(sampleSession({}, new Map(), mulberry32(1))).toEqual([]);
  });

  it("random left/right is balanced over 1000 sessions (40–60%)", () => {
    const index = makeIndex(["t0", "t1", "t2", "t3"], ["a", "b", "c"]);
    const rng = mulberry32(42);
    let total = 0;
    let alphabeticalOnLeft = 0;
    for (let i = 0; i < 1000; i++) {
      for (const m of sampleSession(index, new Map(), rng)) {
        total++;
        if (index[m.leftId].model < index[m.rightId].model) alphabeticalOnLeft++;
      }
    }
    const share = alphabeticalOnLeft / total;
    expect(share).toBeGreaterThan(0.4);
    expect(share).toBeLessThan(0.6);
  });
});
