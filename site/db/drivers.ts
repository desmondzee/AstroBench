// No `server-only` here so plain Node scripts (db/run-migrate.ts) can use it; app code imports via `@/lib/db`.
import postgres from "postgres";

/** Minimal query surface shared by production Postgres and the in-memory test database. */
export interface Db {
  /**
   * Run one statement with `$1`-style params and return its rows.
   *
   * Param convention (identical on both drivers): jsonb values are passed as
   * `JSON.stringify(x)` with an explicit `$n::jsonb` cast; arrays are passed as JS arrays with an
   * explicit cast such as `$n::timestamptz[]`. `count(*)` and other int8 results come back as numbers.
   */
  query<T = Record<string, unknown>>(sql: string, params?: unknown[]): Promise<T[]>;
  /** Run one or more statements with no params (used for migrations). */
  exec(sql: string): Promise<void>;
  close(): Promise<void>;
}

export interface PostgresOptions {
  max?: number;
  idle_timeout?: number;
  connect_timeout?: number;
}

export function postgresDb(url: string, options: PostgresOptions = {}): Db {
  const sql = postgres(url, {
    // `prepare: false` keeps this working behind Neon's pgbouncer pooler.
    prepare: false,
    onnotice: () => {}, // "already exists, skipping" notices from idempotent migrations
    max: 5,
    ...options,
    // PGlite returns int8 (e.g. count(*)) as number; make the postgres driver match.
    types: {
      bigint: { to: 20, from: [20], parse: (x: string) => Number(x), serialize: (x: unknown) => String(x) },
      // The driver would JSON.stringify our already-stringified jsonb params (double encoding);
      // pass strings through so the shared `JSON.stringify(x)` + `$n::jsonb` convention holds.
      json: {
        to: 114,
        from: [114, 3802],
        parse: (x: string) => JSON.parse(x),
        serialize: (x: unknown) => (typeof x === "string" ? x : JSON.stringify(x)),
      },
    },
  });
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
