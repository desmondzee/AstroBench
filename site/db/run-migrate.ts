// Usage: pnpm db:migrate   (reads DATABASE_URL)
import { postgresDb } from "./drivers";
import { migrate } from "./migrate";

const url = process.env.DATABASE_URL;
if (!url) {
  console.error("DATABASE_URL is not set");
  process.exit(1);
}
const db = postgresDb(url, { max: 1 });
try {
  await migrate(db);
  console.log("schema applied");
} finally {
  await db.close();
}
