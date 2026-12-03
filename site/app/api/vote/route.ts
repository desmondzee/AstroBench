import { getDb } from "@/lib/db";
import { getVoteIndex } from "@/lib/manifest";
import {
  isChoice,
  isIdx,
  isSessionId,
  markShown,
  readJsonObject,
  recordVote,
  requestIpHash,
  type VoteResult,
} from "@/lib/sessions";

const STATUS: Record<VoteResult, number> = { ok: 200, duplicate: 409, rate_limited: 429, bad_request: 400 };

/**
 * `{sessionId, idx, event: "shown"}` records when a matchup was displayed;
 * `{sessionId, idx, choice}` records the vote (200, 409 duplicate, 429 rate limited, 400).
 */
export async function POST(req: Request) {
  const body = await readJsonObject(req);
  const { sessionId, idx, event, choice } = body ?? {};
  const now = new Date();

  let result: VoteResult = "bad_request";
  if (isSessionId(sessionId) && isIdx(idx)) {
    if (event === "shown") {
      result = await markShown(getDb(), sessionId, idx, now);
    } else if (event === undefined && isChoice(choice)) {
      result = await recordVote(getDb(), getVoteIndex(), { sessionId, idx, choice }, requestIpHash(req), now);
    }
  }
  return Response.json({ result }, { status: STATUS[result] });
}
