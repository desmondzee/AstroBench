import { computeRatings, loadVotes, storeRatings } from "@/lib/bt";
import { getDb } from "@/lib/db";
import { getManifest } from "@/lib/manifest";

/**
 * Daily Vercel cron (see vercel.json; Hobby plans allow only daily crons): recompute every leaderboard from all stored votes and
 * append the result to `ratings`. Vercel sends `Authorization: Bearer ${CRON_SECRET}`.
 */
export async function GET(req: Request) {
  const secret = process.env.CRON_SECRET;
  if (!secret || req.headers.get("authorization") !== `Bearer ${secret}`) {
    return Response.json({ error: "unauthorized" }, { status: 401 });
  }

  const db = getDb();
  const votes = await loadVotes(db);
  const payload = computeRatings(votes, getManifest());
  await storeRatings(db, payload);
  return Response.json({ computedAt: payload.computedAt, votes: votes.length });
}
