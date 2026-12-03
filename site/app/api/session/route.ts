import { getDb } from "@/lib/db";
import { getVoteIndex } from "@/lib/manifest";
import { createSession, isPool, readJsonObject, requestIpHash } from "@/lib/sessions";

/** Start a voting session: `{pool}` -> `{id, matchups}` with opaque image ids only (429 past the hourly cap). */
export async function POST(req: Request) {
  const body = await readJsonObject(req);
  const pool = body?.pool ?? "unknown";
  if (!body || !isPool(pool)) return Response.json({ error: "bad_request" }, { status: 400 });

  const session = await createSession(getDb(), getVoteIndex(), pool, requestIpHash(req), Math.random);
  if (session === "rate_limited") return Response.json({ error: "rate_limited" }, { status: 429 });
  return Response.json(session);
}
