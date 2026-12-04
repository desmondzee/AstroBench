import { getDb } from "@/lib/db";
import { getVoteIndex } from "@/lib/manifest";
import { createSession, isPool, readJsonObject, requestIpHash } from "@/lib/sessions";
import { ownerCookie, signOwner } from "@/lib/unlock";

/**
 * Start a voting session: `{pool}` -> `{id, matchups}` with opaque image ids only (429 past the hourly cap),
 * plus the session's owner cookie.
 */
export async function POST(req: Request) {
  const body = await readJsonObject(req);
  const pool = body?.pool ?? "unknown";
  if (!body || !isPool(pool)) return Response.json({ error: "bad_request" }, { status: 400 });

  const session = await createSession(getDb(), getVoteIndex(), pool, requestIpHash(req), Math.random);
  if (session === "rate_limited") return Response.json({ error: "rate_limited" }, { status: 429 });

  // Marks this browser as the session's owner: only it may unlock the gallery at the reveal.
  const headers = new Headers();
  try {
    headers.append("set-cookie", ownerCookie(signOwner(session.id)));
  } catch (err) {
    console.error(`Session: no owner cookie, so its reveal will not unlock the gallery: ${(err as Error).message}`);
  }
  return Response.json(session, { headers });
}
