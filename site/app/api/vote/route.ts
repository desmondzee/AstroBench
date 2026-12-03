import { getDb } from "@/lib/db";
import { getVoteIndex } from "@/lib/manifest";
import { markShown, readJsonObject, recordVote, requestIpHash, type VoteResult } from "@/lib/sessions";

const STATUS: Record<VoteResult, number> = { ok: 200, duplicate: 409, rate_limited: 429, bad_request: 400 };

/**
 * `{sessionId, idx, event: "shown"}` records when a matchup was displayed;
 * `{sessionId, idx, choice}` records the vote (200, 409 duplicate, 429 rate limited, 400).
 */
export async function POST(req: Request) {
  const body = await readJsonObject(req);
  if (!body) return Response.json({ result: "bad_request" }, { status: 400 });
  const { sessionId, idx, event, choice } = body;
  const now = new Date();

  const result: VoteResult =
    event === "shown"
      ? await markShown(getDb(), sessionId as string, idx as number, now)
      : event === undefined
        ? await recordVote(
            getDb(),
            getVoteIndex(),
            { sessionId: sessionId as string, idx: idx as number, choice: choice as never },
            requestIpHash(req),
            now,
          )
        : "bad_request";
  return Response.json({ result }, { status: STATUS[result] });
}
