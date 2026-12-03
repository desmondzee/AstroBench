import "server-only";
import { readFileSync } from "node:fs";
import path from "node:path";
import postgres from "postgres";

/** Minimal query surface shared by production Postgres and the in-memory test database. */
export interface Db {
  /** Run one statement with `$1`-style params and return its rows. */
  query<T = Record<string, unknown>>(sql: string, params?: unknown[]): Promise<T[]>;
  /** Run one or more statements with no params (used for migrations). */
  exec(sql: string): Promise<void>;
  close(): Promise<void>;
}

export function postgresDb(url: string): Db {
  // `prepare: false` keeps this working behind Neon's pgbouncer pooler.
  const sql = postgres(url, { prepare: false, max: 5 });
  return {
    async query<T>(text: string, params: unknown[] = []) {
      const rows = await sql.unsafe(text, params as postgres.ParameterOrJSON<never>[]);
      return [...rows] as T[];
    },
    async exec(text) {
      await sql.unsafe(text);
    },
    close: () => sql.end(),
  };
}

/** In-memory Postgres (PGlite) for tests. */
export async function pgliteDb(): Promise<Db> {
  const { PGlite } = await import("@electric-sql/pglite");
  const pg = new PGlite();
  return {
    async query<T>(text: string, params: unknown[] = []) {
      const res = await pg.query<T>(text, params);
      return res.rows;
    },
    async exec(text) {
      await pg.exec(text);
    },
    close: () => pg.close(),
  };
}

/** Apply `db/schema.sql`; every statement is `create ... if not exists`, so this is idempotent. */
export async function migrate(db: Db): Promise<void> {
  const schema = readFileSync(path.join(import.meta.dirname, "..", "db", "schema.sql"), "utf8");
  await db.exec(schema);
}
