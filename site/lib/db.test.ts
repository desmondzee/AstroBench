import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { migrate, pgliteDb, postgresDb, type Db } from "./db";

const SESSION = "11111111-1111-4111-8111-111111111111";

const insertVote = (db: Db, idx: number, choice = "left") =>
  db.query(
    `insert into votes (session_id, idx, target, model_left, model_right, choice, pool, fast, ip_hash)
     values ($1, $2, 'm31', 'model-a', 'model-b', $3, 'astro', false, 'hash')`,
    [SESSION, idx, choice],
  );

const insertSession = (db: Db, matchups: unknown, shownAt: Date[] = []) =>
  db.query(
    `insert into sessions (id, pool, ip_hash, matchups, shown_at)
     values ($1, 'public', 'hash', $2::jsonb, $3::timestamptz[])`,
    [SESSION, JSON.stringify(matchups), shownAt],
  );

// The same contract runs against PGlite (always) and a real Postgres (when TEST_DATABASE_URL is set).
const drivers: [string, () => Promise<Db>, boolean][] = [
  ["pglite", pgliteDb, true],
  ["postgres", async () => postgresDb(process.env.TEST_DATABASE_URL!, { max: 1 }), !!process.env.TEST_DATABASE_URL],
];

describe.each(drivers)("db contract: %s", (_name, open, enabled) => {
  let db: Db;
  beforeEach(async (ctx) => {
    if (!enabled) return ctx.skip();
    db = await open();
    await migrate(db);
    await db.exec("truncate sessions, votes, ratings");
  });
  afterEach(async () => {
    await db?.close();
  });

  it("migrate runs twice without error", async () => {
    await expect(migrate(db)).resolves.toBeUndefined();
  });

  it("round-trips jsonb matchups passed as JSON.stringify with ::jsonb", async () => {
    const matchups = [{ target: "m31", leftId: "a1", rightId: "b2" }];
    await insertSession(db, matchups);
    const rows = await db.query<{ matchups: typeof matchups; created_at: Date }>(
      "select matchups, created_at from sessions where id = $1",
      [SESSION],
    );
    expect(rows[0].matchups).toEqual(matchups);
    expect(rows[0].created_at).toBeInstanceOf(Date);
  });

  it("writes shown_at as timestamptz[] and updates one index", async () => {
    const t0 = new Date("2026-01-01T00:00:00.000Z");
    const t1 = new Date("2026-01-01T00:05:00.000Z");
    await insertSession(db, [], [t0, t0]);
    await db.query("update sessions set shown_at[$2::int + 1] = $3::timestamptz where id = $1", [SESSION, 1, t1]);
    const [row] = await db.query<{ shown_at: Date[] }>("select shown_at from sessions where id = $1", [SESSION]);
    expect(row.shown_at[0]).toBeInstanceOf(Date);
    expect(row.shown_at.map((d) => d.toISOString())).toEqual([t0.toISOString(), t1.toISOString()]);
  });

  it("returns count(*) as a number", async () => {
    await insertVote(db, 0);
    await insertVote(db, 1);
    const [row] = await db.query<{ n: number }>("select count(*) as n from votes");
    expect(row.n).toBe(2);
    expect(typeof row.n).toBe("number");
  });

  it("raises a unique violation for a duplicate (session_id, idx)", async () => {
    await insertVote(db, 0);
    await expect(insertVote(db, 0)).rejects.toMatchObject({ code: "23505" });
    await expect(insertVote(db, 1)).resolves.toEqual([]);
  });

  it("rejects a choice outside left/right/skip", async () => {
    await expect(insertVote(db, 0, "tie")).rejects.toMatchObject({ code: "23514" });
  });
});
