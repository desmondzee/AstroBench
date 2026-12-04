import { getManifest, getVoteIndex } from "@/lib/manifest";
import { classifyMedia, contentType, mediaPath, openMedia, type MediaClass } from "@/lib/media-files";
import { requestAccess } from "@/lib/unlock";

const CACHE: Record<MediaClass, string> = {
  vote: "public, max-age=3600, immutable",
  neutral: "public, max-age=3600",
  // Served per visitor: a shared cache must never hand it to someone who has not unlocked it.
  labelled: "private, no-store",
};

/** Same answer for unknown, locked and missing files, and never cached, so it reveals nothing. */
const notFound = () =>
  new Response("Not found", {
    status: 404,
    headers: { "content-type": "text/plain; charset=utf-8", "cache-control": "private, no-store" },
  });

/**
 * The generated media (see lib/media-files.ts): vote images, hero copies and raw previews for anyone;
 * model-labelled files only for visitors who finished a vote session (or once the round is closed).
 */
export async function GET(req: Request, { params }: { params: Promise<{ path: string[] }> }) {
  const rel = mediaPath((await params).path);
  const kind = rel === null ? null : classifyMedia(getManifest(), getVoteIndex(), rel);
  if (rel === null || kind === null) return notFound();
  if (kind === "labelled" && !requestAccess(req).unlocked) return notFound();

  const file = await openMedia(rel);
  if (!file) return notFound();
  return new Response(file.stream, {
    headers: {
      "content-type": contentType(rel),
      "content-length": String(file.size),
      "cache-control": CACHE[kind],
      "x-content-type-options": "nosniff",
    },
  });
}

/** Headers only; the file stream is cancelled at once, which closes the file. */
export async function HEAD(req: Request, context: { params: Promise<{ path: string[] }> }) {
  const res = await GET(req, context);
  await res.body?.cancel();
  return new Response(null, { status: res.status, headers: res.headers });
}
