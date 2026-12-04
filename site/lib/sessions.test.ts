import { createHash } from "node:crypto";
import path from "node:path";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { migrate, pgliteDb, type Db } from "./db";
import type { VoteIndex } from "./manifest";
import { pairKey } from "./sampling";
import { createSession, hashIp, markShown, recordVote, reveal, type Pool } from "./sessions";
import { accessFrom, OWNER_COOKIE, signOwner, UNLOCK_COOKIE, verifyOwner, verifyUnlock } from "./unlock";

const unlockOf = (res: Response) => {
  const header = res.headers.get("set-cookie");
  const value = header?.match(new RegExp(`^${UNLOCK_COOKIE}=([^;]+)`))?.[1];
  return { header, value };
};

// Route handlers use the production `getDb()`; point it at the in-memory test database.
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
process.env.SITE_DATA_DIR = FIXTURES;
process.env.IP_SALT = "test-salt";

const { getManifest, getVoteIndex } = await import("./manifest");
const { POST: postSession } = await import("../app/api/session/route");
const { POST: postVote } = await import("../app/api/vote/route");
const { GET: getReveal } = await import("../app/api/session/[id]/reveal/route");

/** 4 targets x 3 models: plenty of pairs for a full 8-matchup session. */
const INDEX: VoteIndex = {};
for (const [t, target] of ["m31", "m42", "m45", "ngc7000"].entries()) {
  for (const [m, model] of ["model-a", "model-b", "model-c"].entries()) {
    INDEX[`img${t}${m}`] = { model, target, w: 2000 + m, h: 1000 + t };
  }
}

const T0 = new Date("2026-12-03T12:00:00Z");
const at = (ms: number) => new Date(T0.getTime() + ms);
const fixedRng = () => 0.25;

// A fresh database per test keeps vote counts, rate limits and pair counts independent of test order.
let db: Db;
beforeEach(async () => {
  db = await pgliteDb();
  await migrate(db);
  state.db = db;
});
afterEach(async () => {
  state.db = undefined;
  await db.close();
});

async function newSession(pool: Pool, ipHash: string, rng: () => number = fixedRng) {
  const session = await createSession(db, INDEX, pool, ipHash, rng);
  if (session === "rate_limited") throw new Error("unexpected rate limit");
  return session;
}

/** Insert `count` sessions for `ipHash`, created `ageS + i` seconds before the database's now(). */
const insertSessions = (ipHash: string, count: number, ageS: number) =>
  db.query(
    `insert into sessions (id, pool, ip_hash, matchups, created_at)
     select gen_random_uuid(), 'public', $1, '[]'::jsonb, now() - make_interval(secs => $2::int + g)
     from generate_series(0, $3::int - 1) as g`,
    [ipHash, ageS, count],
  );

const jsonRequest = (url: string, body: unknown, ip = "203.0.113.7") =>
  new Request(url, {
    method: "POST",
    headers: { "content-type": "application/json", "x-forwarded-for": `${ip}, 10.0.0.1` },
    body: JSON.stringify(body),
  });

async function voteRow(sessionId: string, idx: number) {
  const rows = await db.query<{ fast: boolean; choice: string; pool: string; ip_hash: string }>(
    "select fast, choice, pool, ip_hash from votes where session_id = $1 and idx = $2",
    [sessionId, idx],
  );
  return rows[0];
}

describe("hashIp", () => {
  it("is sha256(ip + salt) in hex", () => {
    expect(hashIp("1.2.3.4", "salt")).toBe(createHash("sha256").update("1.2.3.4salt").digest("hex"));
    expect(hashIp("1.2.3.4", "salt")).not.toBe(hashIp("1.2.3.4", "pepper"));
  });
});

describe("session api", () => {
  it("session api payload has no model names", async () => {
    const res = await postSession(jsonRequest("http://test/api/session", { pool: "astro" }));
    expect(res.status).toBe(200);
    const text = await res.text();
    const body = JSON.parse(text);

    const fixtureIndex = getVoteIndex();
    expect(body.matchups).toHaveLength(1); // only california has two passing images
    expect(Object.keys(body).sort()).toEqual(["id", "matchups"]);
    const m = body.matchups[0];
    expect(Object.keys(m).sort()).toEqual(["left", "right", "target"]);
    expect(Object.keys(m.left).sort()).toEqual(["h", "id", "w"]);
    expect(fixtureIndex[m.left.id].target).toBe("california");

    for (const model of getManifest().models) {
      expect(text).not.toContain(model.slug);
      expect(text).not.toContain(model.label);
    }
    for (const img of Object.values(fixtureIndex)) expect(text).not.toContain(img.model);

    const rows = await db.query<{ pool: string; ip_hash: string }>(
      "select pool, ip_hash from sessions where id = $1",
      [body.id],
    );
    expect(rows[0]).toEqual({ pool: "astro", ip_hash: hashIp("203.0.113.7", "test-salt") });
  });

  it("rejects an unknown pool and stores a missing pool as unknown", async () => {
    const bad = await postSession(jsonRequest("http://test/api/session", { pool: "pro" }));
    expect(bad.status).toBe(400);
    const ok = await postSession(jsonRequest("http://test/api/session", {}));
    expect(ok.status).toBe(200);
    const { id } = await ok.json();
    const rows = await db.query<{ pool: string }>("select pool from sessions where id = $1", [id]);
    expect(rows[0].pool).toBe("unknown");
  });

  it("createSession stores matchups and returns them without model names", async () => {
    const session = await newSession("public", "h-create");
    expect(session.matchups).toHaveLength(8);
    const rows = await db.query<{ matchups: { target: string; leftId: string; rightId: string }[] }>(
      "select matchups from sessions where id = $1",
      [session.id],
    );
    expect(rows[0].matchups.map((m) => ({ target: m.target, left: m.leftId, right: m.rightId }))).toEqual(
      session.matchups.map((m) => ({ target: m.target, left: m.left.id, right: m.right.id })),
    );
    expect(session.matchups[0].left).toEqual({
      id: session.matchups[0].left.id,
      w: INDEX[session.matchups[0].left.id].w,
      h: INDEX[session.matchups[0].left.id].h,
    });
    expect(JSON.stringify(session)).not.toMatch(/model-/);
  });

  it("createSession steers toward pairs with fewer rated votes", async () => {
    // m42 (all pairs) and m31 a-c / b-c already have a rated vote; skips and fast votes do not count,
    // so m31 a-b is still unrated, as are all m45 and ngc7000 pairs.
    const other = "22222222-2222-4222-8222-222222222222";
    const rated = [
      ["m42", "model-a", "model-b"],
      ["m42", "model-a", "model-c"],
      ["m42", "model-b", "model-c"],
      ["m31", "model-a", "model-c"],
      ["m31", "model-c", "model-b"],
    ];
    for (const [i, [target, l, r]] of rated.entries()) {
      await db.query(
        `insert into votes (session_id, idx, target, model_left, model_right, choice, pool, fast, ip_hash, voted_at)
         values ($1, $2, $3, $4, $5, 'left', 'public', false, 'h-steer', $6::timestamptz)`,
        [other, i, target, l, r, T0.toISOString()],
      );
    }
    await db.query(
      `insert into votes (session_id, idx, target, model_left, model_right, choice, pool, fast, ip_hash, voted_at)
       values ($1, 10, 'm31', 'model-b', 'model-a', 'skip', 'public', false, 'h', $2::timestamptz),
              ($1, 11, 'm31', 'model-a', 'model-b', 'left', 'public', true, 'h', $2::timestamptz)`,
      [other, T0.toISOString()],
    );
    const ratedKeys = new Set(rated.map(([t, l, r]) => pairKey(t, l, r)));
    const keyOf = (m: { target: string; left: { id: string }; right: { id: string } }) =>
      pairKey(m.target, INDEX[m.left.id].model, INDEX[m.right.id].model);

    for (const seed of [0.1, 0.5, 0.9]) {
      let x = seed;
      const rng = () => (x = (x * 9301 + 0.49297) % 1);
      const next = await newSession("public", "h-steer", rng);
      const keys = next.matchups.map(keyOf);
      expect(keys).toHaveLength(8);
      // All unrated pairs that fit the per-target cap are taken (m31 x1, m45 x2, ngc7000 x2).
      expect(keys.filter((k) => !ratedKeys.has(k))).toHaveLength(5);
      expect(keys).toContain(pairKey("m31", "model-a", "model-b"));
    }
  });
  it("createSession shuffles the sampled matchups", async () => {
    // Distinct pair counts per target make the sampler's priority order fixed:
    // m31, m31, m42, m42, m45, m45, ngc7000, ngc7000.
    const other = "88888888-8888-4888-8888-888888888888";
    let i = 0;
    for (const [target, votes] of [["m42", 1], ["m45", 2], ["ngc7000", 3]] as const) {
      for (const [l, r] of [["model-a", "model-b"], ["model-a", "model-c"], ["model-b", "model-c"]]) {
        for (let v = 0; v < votes; v++) {
          await db.query(
            `insert into votes (session_id, idx, target, model_left, model_right, choice, pool, fast, ip_hash)
             values ($1, $2, $3, $4, $5, 'left', 'public', false, 'h')`,
            [other, i++, target, l, r],
          );
        }
      }
    }
    let x = 0.123;
    const rng = () => (x = (x * 9301 + 0.49297) % 1);
    const orders = new Set<string>();
    let m31Adjacent = 0;
    for (let n = 0; n < 40; n++) {
      const targets = (await newSession("public", `h-shuffle-${n}`, rng)).matchups.map((m) => m.target);
      expect([...targets].sort()).toEqual(["m31", "m31", "m42", "m42", "m45", "m45", "ngc7000", "ngc7000"]);
      orders.add(targets.join(","));
      if (Math.abs(targets.indexOf("m31") - targets.lastIndexOf("m31")) === 1) m31Adjacent++;
    }
    expect(orders.size).toBeGreaterThan(20);
    expect(m31Adjacent).toBeLessThan(25);
  });

  it("61st session in an hour from same ip_hash is rate_limited", async () => {
    await insertSessions("h-many", 60, 1); // 60 sessions in the last minute or so
    expect(await createSession(db, INDEX, "public", "h-many", fixedRng)).toBe("rate_limited");
    // Another ip_hash is unaffected.
    expect(await createSession(db, INDEX, "public", "h-few", fixedRng)).not.toBe("rate_limited");

    // Sessions older than an hour don't count.
    await insertSessions("h-old", 60, 3601);
    await insertSessions("h-old", 59, 1);
    expect(await createSession(db, INDEX, "public", "h-old", fixedRng)).not.toBe("rate_limited");
    expect(await createSession(db, INDEX, "public", "h-old", fixedRng)).toBe("rate_limited");
  });

  it("the session route answers 429 past the hourly session cap", async () => {
    const ip = "192.0.2.80";
    await insertSessions(hashIp(ip, "test-salt"), 60, 1);
    const res = await postSession(jsonRequest("http://test/api/session", { pool: "astro" }, ip));
    expect(res.status).toBe(429);
    expect((await postSession(jsonRequest("http://test/api/session", { pool: "astro" }, "192.0.2.81"))).status).toBe(200);
  });
});

describe("votes", () => {
  it("records a vote with the session pool and the voter's ip hash", async () => {
    const s = await newSession("astro", "h-session");
    expect(await recordVote(db, INDEX, { sessionId: s.id, idx: 0, choice: "right" }, "h-voter", T0)).toBe("ok");
    expect(await voteRow(s.id, 0)).toMatchObject({ choice: "right", pool: "astro", ip_hash: "h-voter" });
    const stored = await db.query<{ target: string; model_left: string; model_right: string }>(
      "select target, model_left, model_right from votes where session_id = $1 and idx = 0",
      [s.id],
    );
    expect(stored[0]).toEqual({
      target: s.matchups[0].target,
      model_left: INDEX[s.matchups[0].left.id].model,
      model_right: INDEX[s.matchups[0].right.id].model,
    });
  });

  it("second vote on same idx is 409", async () => {
    const s = await newSession("public", "h-dup");
    expect(await recordVote(db, INDEX, { sessionId: s.id, idx: 3, choice: "left" }, "h-dup", T0)).toBe("ok");
    expect(await recordVote(db, INDEX, { sessionId: s.id, idx: 3, choice: "right" }, "h-dup", at(5000))).toBe(
      "duplicate",
    );
    expect((await voteRow(s.id, 3)).choice).toBe("left");

    // Through the route: the fixture session has one matchup.
    const created = await postSession(jsonRequest("http://test/api/session", { pool: "public" }, "198.51.100.9"));
    const { id } = await created.json();
    const vote = () =>
      postVote(jsonRequest("http://test/api/vote", { sessionId: id, idx: 0, choice: "left" }, "198.51.100.9"));
    expect((await vote()).status).toBe(200);
    expect((await vote()).status).toBe(409);
  });

  it("rejects malformed votes with 400", async () => {
    const s = await newSession("public", "h-bad");
    const cases = [
      { sessionId: s.id, idx: 8, choice: "left" }, // past the last matchup
      { sessionId: s.id, idx: -1, choice: "left" },
      { sessionId: s.id, idx: 1.5, choice: "left" },
      { sessionId: s.id, idx: 0, choice: "tie" },
      { sessionId: "not-a-uuid", idx: 0, choice: "left" },
      { sessionId: "33333333-3333-4333-8333-333333333333", idx: 0, choice: "left" }, // no such session
    ];
    for (const c of cases) {
      expect(await recordVote(db, INDEX, c as never, "h-bad", T0)).toBe("bad_request");
    }
    const res = await postVote(
      new Request("http://test/api/vote", { method: "POST", body: "{not json", headers: { "x-forwarded-for": "1.1.1.1" } }),
    );
    expect(res.status).toBe(400);
    expect((await postVote(jsonRequest("http://test/api/vote", cases[0]))).status).toBe(400);
    expect((await postVote(jsonRequest("http://test/api/vote", { ...cases[0], event: "shown" }))).status).toBe(400);
  });

  it("vote under 1500ms after shown is fast", async () => {
    const s = await newSession("public", "h-fast");
    expect(await markShown(db, s.id, 0, T0)).toBe("ok");
    expect(await recordVote(db, INDEX, { sessionId: s.id, idx: 0, choice: "left" }, "h-fast", at(1499))).toBe("ok");
    expect((await voteRow(s.id, 0)).fast).toBe(true);

    expect(await markShown(db, s.id, 1, at(10_000))).toBe("ok");
    // A repeated "shown" (e.g. a re-render) must not reset the clock.
    expect(await markShown(db, s.id, 1, at(11_000))).toBe("ok");
    expect(await recordVote(db, INDEX, { sessionId: s.id, idx: 1, choice: "right" }, "h-fast", at(11_500))).toBe("ok");
    expect((await voteRow(s.id, 1)).fast).toBe(false);

    // Through the routes (fixture index), with real time: shown then voted at once.
    const created = await postSession(jsonRequest("http://test/api/session", { pool: "public" }, "198.51.100.5"));
    const { id } = await created.json();
    const shown = await postVote(jsonRequest("http://test/api/vote", { sessionId: id, idx: 0, event: "shown" }));
    expect(shown.status).toBe(200);
    const res = await postVote(jsonRequest("http://test/api/vote", { sessionId: id, idx: 0, choice: "skip" }));
    expect(res.status).toBe(200);
    expect(await voteRow(id, 0)).toMatchObject({ fast: true, choice: "skip" });
  });

  it("without a shown event, fast falls back to the previous vote, then session creation", async () => {
    const s = await newSession("public", "h-fallback");
    await db.query("update sessions set created_at = $2::timestamptz where id = $1", [s.id, T0.toISOString()]);
    // First vote: measured from created_at.
    await recordVote(db, INDEX, { sessionId: s.id, idx: 0, choice: "left" }, "h-fallback", at(1000));
    expect((await voteRow(s.id, 0)).fast).toBe(true);
    // Measured from the previous vote (t+1000), not from created_at.
    await recordVote(db, INDEX, { sessionId: s.id, idx: 1, choice: "left" }, "h-fallback", at(2000));
    expect((await voteRow(s.id, 1)).fast).toBe(true);
    await recordVote(db, INDEX, { sessionId: s.id, idx: 2, choice: "left" }, "h-fallback", at(5000));
    expect((await voteRow(s.id, 2)).fast).toBe(false);
  });

  it("markShown rejects unknown sessions and out-of-range idx", async () => {
    const s = await newSession("public", "h-shown");
    expect(await markShown(db, s.id, 8, T0)).toBe("bad_request");
    expect(await markShown(db, s.id, -1, T0)).toBe("bad_request");
    expect(await markShown(db, "44444444-4444-4444-8444-444444444444", 0, T0)).toBe("bad_request");
    expect(await markShown(db, "nope", 0, T0)).toBe("bad_request");
  });

  it("301st vote in an hour from same ip_hash is rate_limited", async () => {
    const ip = "h-busy";
    const filler = "55555555-5555-4555-8555-555555555555";
    // 300 votes inside the last hour (oldest 59 minutes ago) and some older ones that no longer count.
    await db.query(
      `insert into votes (session_id, idx, target, model_left, model_right, choice, pool, fast, ip_hash, voted_at)
       select $1, g, 'm31', 'model-a', 'model-b', 'left', 'public', false, $2,
              $3::timestamptz - make_interval(secs => case when g < 300 then 1 + g * 11 else 3601 + g end)
       from generate_series(0, 349) as g`,
      [filler, ip, T0.toISOString()],
    );
    const s = await newSession("public", ip);
    expect(await recordVote(db, INDEX, { sessionId: s.id, idx: 0, choice: "left" }, ip, T0)).toBe("rate_limited");
    expect(await voteRow(s.id, 0)).toBeUndefined();
    // Another ip_hash is unaffected.
    expect(await recordVote(db, INDEX, { sessionId: s.id, idx: 0, choice: "left" }, "h-calm", T0)).toBe("ok");
    // An hour later the window has moved on.
    expect(await recordVote(db, INDEX, { sessionId: s.id, idx: 1, choice: "left" }, ip, at(3_600_000))).toBe("ok");
  });

  it("the vote route answers 429 once the ip is over the limit", async () => {
    const ip = "192.0.2.44";
    const h = hashIp(ip, "test-salt");
    await db.query(
      `insert into votes (session_id, idx, target, model_left, model_right, choice, pool, fast, ip_hash, voted_at)
       select '66666666-6666-4666-8666-666666666666', g, 'm31', 'a', 'b', 'left', 'public', false, $1, now()
       from generate_series(0, 299) as g`,
      [h],
    );
    const created = await postSession(jsonRequest("http://test/api/session", { pool: "public" }, ip));
    const { id } = await created.json();
    const res = await postVote(jsonRequest("http://test/api/vote", { sessionId: id, idx: 0, choice: "left" }, ip));
    expect(res.status).toBe(429);
  });
  it("rejects huge idx values with 400 instead of a database error", async () => {
    const s = await newSession("public", "h-idx");
    for (const idx of [64, 2 ** 31, 1e15, Number.MAX_SAFE_INTEGER]) {
      expect(await recordVote(db, INDEX, { sessionId: s.id, idx, choice: "left" }, "h-idx", T0)).toBe("bad_request");
      expect(await markShown(db, s.id, idx, T0)).toBe("bad_request");
      for (const body of [
        { sessionId: s.id, idx, choice: "left" },
        { sessionId: s.id, idx, event: "shown" },
      ]) {
        expect((await postVote(jsonRequest("http://test/api/vote", body))).status).toBe(400);
      }
    }
  });

  it("marking every matchup shown up front doesn't defeat the fast-vote rule", async () => {
    const s = await newSession("public", "h-preshown");
    for (let idx = 0; idx < s.matchups.length; idx++) await markShown(db, s.id, idx, T0);
    // Slow first vote; then each next vote is timed from the previous vote, not from the stale shown time.
    await recordVote(db, INDEX, { sessionId: s.id, idx: 0, choice: "left" }, "h-preshown", at(5000));
    await recordVote(db, INDEX, { sessionId: s.id, idx: 1, choice: "left" }, "h-preshown", at(5300));
    await recordVote(db, INDEX, { sessionId: s.id, idx: 2, choice: "left" }, "h-preshown", at(5600));
    await recordVote(db, INDEX, { sessionId: s.id, idx: 3, choice: "left" }, "h-preshown", at(7200));
    expect((await voteRow(s.id, 0)).fast).toBe(false);
    expect((await voteRow(s.id, 1)).fast).toBe(true);
    expect((await voteRow(s.id, 2)).fast).toBe(true);
    expect((await voteRow(s.id, 3)).fast).toBe(false);

    // A shown time later than the previous vote still wins.
    await markShown(db, s.id, 4, T0); // already set: unchanged
    await db.query("update sessions set shown_at[6] = $2::timestamptz where id = $1", [s.id, at(20_000).toISOString()]);
    await recordVote(db, INDEX, { sessionId: s.id, idx: 5, choice: "left" }, "h-preshown", at(21_000));
    expect((await voteRow(s.id, 5)).fast).toBe(true);
  });
});

describe("reveal", () => {
  it("reveal is incomplete until all voted", async () => {
    const s = await newSession("public", "h-reveal");
    expect(await reveal(db, s.id)).toBe("incomplete");
    for (let idx = 0; idx < 7; idx++) {
      await recordVote(db, INDEX, { sessionId: s.id, idx, choice: idx === 3 ? "skip" : "left" }, "h-reveal", at(idx * 5000));
    }
    expect(await reveal(db, s.id)).toBe("incomplete");
    const params = { params: Promise.resolve({ id: s.id }) };
    expect((await getReveal(new Request(`http://test/api/session/${s.id}/reveal`), params)).status).toBe(403);

    await recordVote(db, INDEX, { sessionId: s.id, idx: 7, choice: "skip" }, "h-reveal", at(60_000));
    expect(await reveal(db, s.id)).not.toBe("incomplete");
    expect((await getReveal(new Request(`http://test/api/session/${s.id}/reveal`), params)).status).toBe(200);
  });

  it("reveal of an unknown session is not found", async () => {
    expect(await reveal(db, "77777777-7777-4777-8777-777777777777")).toBe("not_found");
    expect(await reveal(db, "garbage")).toBe("not_found");
    const res = await getReveal(new Request("http://test/api/session/garbage/reveal"), {
      params: Promise.resolve({ id: "garbage" }),
    });
    expect(res.status).toBe(404);
  });

  it("reveal names models and favourite", async () => {
    const s = await newSession("public", "h-fav");
    const choices = ["left", "right", "left", "skip", "left", "right", "left", "left"] as const;
    for (const [idx, choice] of choices.entries()) {
      await recordVote(db, INDEX, { sessionId: s.id, idx, choice }, "h-fav", at(idx * 5000));
    }
    const result = await reveal(db, s.id);
    if (typeof result === "string") throw new Error(result);

    const expectedPicks = s.matchups.map((m, idx) => {
      const left = INDEX[m.left.id].model;
      const right = INDEX[m.right.id].model;
      const choice = choices[idx];
      return {
        target: m.target,
        chosenModel: choice === "right" ? right : left,
        otherModel: choice === "right" ? left : right,
        choice,
      };
    });
    expect(result.picks).toEqual(expectedPicks);

    const tally = new Map<string, number>();
    for (const p of expectedPicks) {
      if (p.choice !== "skip") tally.set(p.chosenModel, (tally.get(p.chosenModel) ?? 0) + 1);
    }
    const best = Math.max(...tally.values());
    expect(result.favourite?.count).toBe(best);
    expect(tally.get(result.favourite!.model)).toBe(best);

    // The route returns the same picks and favourite (plus display labels, checked below).
    const res = await getReveal(new Request("http://test/reveal"), { params: Promise.resolve({ id: s.id }) });
    const body = await res.json();
    expect(body.picks).toEqual(expectedPicks);
    expect(body.favourite).toEqual(result.favourite);
  });

  it("favourite is null when every matchup was skipped", async () => {
    const s = await newSession("public", "h-skip");
    for (let idx = 0; idx < s.matchups.length; idx++) {
      await recordVote(db, INDEX, { sessionId: s.id, idx, choice: "skip" }, "h-skip", at(idx * 5000));
    }
    const result = await reveal(db, s.id);
    if (typeof result === "string") throw new Error(result);
    expect(result.favourite).toBeNull();
    expect(result.picks).toHaveLength(8);
  });

  it("the reveal route unlocks the gallery only for a complete session, in the browser that voted", async () => {
    const s = await newSession("public", "h-unlock");
    const owner = { cookie: `${OWNER_COOKIE}=${signOwner(s.id)}` };
    const params = { params: Promise.resolve({ id: s.id }) };
    const revealAs = (headers: Record<string, string> = owner) =>
      getReveal(new Request("http://test/reveal", { headers }), params);

    for (let idx = 0; idx < 7; idx++) {
      await recordVote(db, INDEX, { sessionId: s.id, idx, choice: "left" }, "h-unlock", at(idx * 5000));
      const res = await revealAs();
      expect(res.status).toBe(403);
      expect(res.headers.get("set-cookie")).toBeNull();
    }
    const missing = await getReveal(new Request("http://test/reveal", { headers: owner }), {
      params: Promise.resolve({ id: "77777777-7777-4777-8777-777777777777" }),
    });
    expect(missing.status).toBe(404);
    expect(missing.headers.get("set-cookie")).toBeNull();

    await recordVote(db, INDEX, { sessionId: s.id, idx: 7, choice: "right" }, "h-unlock", at(60_000));
    const res = await revealAs();
    expect(res.status).toBe(200);
    const { header, value } = unlockOf(res);
    expect(header).toMatch(/; Path=\/; Max-Age=\d+; HttpOnly; SameSite=Lax/);
    expect(verifyUnlock(value!)).toEqual({ sessionId: s.id });
    expect(accessFrom(value).unlocked).toBe(true);
  });

  it("a finished session's id alone does not unlock another browser", async () => {
    const s = await newSession("public", "h-shared");
    const other = await newSession("public", "h-other");
    for (let idx = 0; idx < s.matchups.length; idx++) {
      await recordVote(db, INDEX, { sessionId: s.id, idx, choice: "left" }, "h-shared", at(idx * 5000));
    }
    const [id, exp] = signOwner(s.id).split(".");
    for (const cookie of [
      undefined, // no owner cookie at all
      `${OWNER_COOKIE}=${signOwner(other.id)}`, // the owner of a different session
      `${OWNER_COOKIE}=${id}.${exp}.AAAA`, // forged
      `${UNLOCK_COOKIE}=${signOwner(s.id)}`, // the right value under the wrong name
    ]) {
      const res = await getReveal(new Request("http://test/reveal", { headers: cookie ? { cookie } : {} }), {
        params: Promise.resolve({ id: s.id }),
      });
      expect(res.status, cookie).toBe(200); // the names are still revealed: only the unlock is withheld
      expect(res.headers.get("set-cookie"), cookie).toBeNull();
    }
  });

  it("starting a session gives its browser the owner cookie, which the reveal then honours", async () => {
    const ip = "198.51.100.91";
    const created = await postSession(jsonRequest("http://test/api/session", { pool: "public" }, ip));
    const { id, matchups } = await created.json();
    const setCookie = created.headers.get("set-cookie") ?? "";
    expect(setCookie).toMatch(new RegExp(`^${OWNER_COOKIE}=[^;]+; Path=/api/session; .*HttpOnly; SameSite=Lax`));
    const owner = setCookie.split(";")[0];
    expect(verifyOwner(owner.slice(OWNER_COOKIE.length + 1))).toEqual({ sessionId: id });

    for (let idx = 0; idx < matchups.length; idx++) {
      await recordVote(db, getVoteIndex(), { sessionId: id, idx, choice: "skip" }, "h-route", at(idx * 5000));
    }
    const res = await getReveal(new Request("http://test/reveal", { headers: { cookie: owner } }), {
      params: Promise.resolve({ id }),
    });
    expect(verifyUnlock(unlockOf(res).value!)).toEqual({ sessionId: id });
  });

  it("the reveal still answers, without unlocking, when UNLOCK_SECRET is unusable", async () => {
    const s = await newSession("public", "h-nosecret");
    for (let idx = 0; idx < s.matchups.length; idx++) {
      await recordVote(db, INDEX, { sessionId: s.id, idx, choice: "skip" }, "h-nosecret", at(idx * 5000));
    }
    const owner = { cookie: `${OWNER_COOKIE}=${signOwner(s.id)}` };
    vi.stubEnv("UNLOCK_SECRET", "too-short");
    const error = vi.spyOn(console, "error").mockImplementation(() => {});
    try {
      const res = await getReveal(new Request("http://test/reveal", { headers: owner }), {
        params: Promise.resolve({ id: s.id }),
      });
      expect(res.status).toBe(200);
      expect(res.headers.get("set-cookie")).toBeNull();
      expect(error).toHaveBeenCalledWith(expect.stringMatching(/UNLOCK_SECRET/));
    } finally {
      error.mockRestore();
      vi.unstubAllEnvs();
    }
  });

  it("the reveal route labels models from the manifest", async () => {
    const created = await postSession(jsonRequest("http://test/api/session", { pool: "astro" }, "198.51.100.77"));
    const { id } = await created.json();
    await postVote(jsonRequest("http://test/api/vote", { sessionId: id, idx: 0, choice: "left" }, "198.51.100.77"));
    const res = await getReveal(new Request("http://test/reveal"), { params: Promise.resolve({ id }) });
    expect(res.status).toBe(200);
    const body = await res.json();
    expect(body.labels).toEqual({
      "claude-opus-5-5-medium": "Claude Opus 5.5",
      "gpt-6-2-sol-medium": "GPT-6.2 Sol",
    });
    expect(body.favourite.count).toBe(1);
  });
});
