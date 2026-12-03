import type { Db } from "./drivers";
import { SCHEMA_SQL } from "./schema";

/** Apply the schema; every statement is `if not exists`, so this is idempotent. */
export async function migrate(db: Db): Promise<void> {
  await db.exec(SCHEMA_SQL);
}
