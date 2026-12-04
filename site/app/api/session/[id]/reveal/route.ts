import { getDb } from "@/lib/db";
import { getManifest } from "@/lib/manifest";
import { reveal } from "@/lib/sessions";
import { requestOwns, signUnlock, unlockCookie, unlockSecret } from "@/lib/unlock";

/**
 * Model names for a finished session: 403 until every matchup has a vote, 404 for unknown ids. A finished
 * session also unlocks the gallery (model-labelled images) with a signed HttpOnly cookie, for the browser
 * holding that session's owner cookie only.
 */
export async function GET(req: Request, { params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  const result = await reveal(getDb(), id);
  const headers = new Headers({ "cache-control": "no-store" });
  if (result === "not_found") return Response.json({ error: "not_found" }, { status: 404, headers });
  if (result === "incomplete") return Response.json({ error: "incomplete" }, { status: 403, headers });

  if (!unlockSecret()) {
    // A misconfigured secret must not cost the voter their reveal; the gallery just stays locked.
    console.error("Reveal: gallery not unlocked: UNLOCK_SECRET must be set to at least 32 characters");
  } else if (requestOwns(req, id)) {
    // Only the browser that voted is unlocked: anyone else holding this URL just sees the names.
    headers.append("set-cookie", unlockCookie(signUnlock(id)));
  }

  const labelOf = new Map(getManifest().models.map((m) => [m.slug, m.label]));
  const labels: Record<string, string> = {};
  for (const pick of result.picks) {
    for (const slug of [pick.chosenModel, pick.otherModel]) labels[slug] = labelOf.get(slug) ?? slug;
  }
  return Response.json({ ...result, labels }, { headers });
}
