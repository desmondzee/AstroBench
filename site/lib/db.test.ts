import { afterEach, describe, expect, it } from "vitest";
import { migrate, pgliteDb, type Db } from "./db";

const SESSION = "11111111-1111-4111-8111-111111111111";

const insertVote = (db: Db, idx: number) =>
  db.query(
    `insert into votes (session_id, idx, target, model_left, model_right, choice, pool, fast, ip_hash)
     values ($1, $2, 'm31', 'model-a', 'model-b', 'left', 'main', false, 'hash')`,
    [SESSION, idx],
  );

describe("db schema", () => {
  let db: Db | undefined;
  afterEach(async () => {
    await db?.close?.();
    db = undefined;
  });

  it("migrate runs twice without error", async () => {
    db = await pgliteDb();
    await migrate(db);
    await expect(migrate(db)).resolves.toBeUndefined();
  });

  it("round-trips a session with jsonb matchups and shown_at", async () => {
    db = await pgliteDb();
    await migrate(db);
    const matchups = [{ target: "m31", leftId: "a1", rightId: "b2" }];
    await db.query(
      `insert into sessions (id, pool, ip_hash, matchups, shown_at) values ($1, 'main', 'hash', $2::jsonb, array[now()])`,
      [SESSION, JSON.stringify(matchups)],
    );
    const rows = await db.query<{ matchups: typeof matchups; shown_at: Date[]; created_at: Date }>(
      "select matchups, shown_at, created_at from sessions where id = $1",
      [SESSION],
    );
    expect(rows[0].matchups).toEqual(matchups);
    expect(rows[0].shown_at).toHaveLength(1);
    expect(rows[0].created_at).toBeInstanceOf(Date);
  });

  it("raises a unique violation for a duplicate (session_id, idx)", async () => {
    db = await pgliteDb();
    await migrate(db);
    await insertVote(db, 0);
    await expect(insertVote(db, 0)).rejects.toMatchObject({ code: "23505" });
    await expect(insertVote(db, 1)).resolves.toEqual([]);
  });

  it("rejects a choice outside left/right/skip", async () => {
    db = await pgliteDb();
    await migrate(db);
    await expect(
      db.query(
        `insert into votes (session_id, idx, target, model_left, model_right, choice, pool, fast, ip_hash)
         values ($1, 0, 'm31', 'a', 'b', 'tie', 'main', false, 'h')`,
        [SESSION],
      ),
    ).rejects.toMatchObject({ code: "23514" });
  });
});
