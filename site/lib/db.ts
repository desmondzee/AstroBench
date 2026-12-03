import "server-only";
import { postgresDb, type Db } from "../db/drivers";

export { postgresDb, pgliteDb, type Db, type PostgresOptions } from "../db/drivers";
export { migrate } from "../db/migrate";

const globalForDb = globalThis as unknown as { __astrobenchDb?: Db };

/**
 * Lazily created, process-wide Postgres client. Cached on `globalThis` so serverless warm
 * invocations and dev hot reloads reuse one connection instead of opening a new one each time.
 */
export function getDb(): Db {
  if (!globalForDb.__astrobenchDb) {
    const url = process.env.DATABASE_URL;
    if (!url) throw new Error("DATABASE_URL is not set");
    globalForDb.__astrobenchDb = postgresDb(url, { max: 1, idle_timeout: 20, connect_timeout: 10 });
  }
  return globalForDb.__astrobenchDb;
}
