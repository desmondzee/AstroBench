import "server-only";
import { open, type FileHandle } from "node:fs/promises";
import { Readable } from "node:stream";
import path from "node:path";
import type { Manifest, VoteIndex } from "./manifest";

/**
 * The generated media tree (`astrobench publish build --out-media`), served by `app/media/[...path]` and
 * never from `public/`: some of it names its model and must stay hidden until a visitor has voted.
 *
 * - `vote`: `v/<id>.webp`, `z/<id>.webp` for ids in the vote index. Opaque, so anyone may load them.
 * - `neutral`: hero copies (`h/<id>.webp`) and target raw previews. Nothing ties them to a model.
 * - `labelled`: everything under `runs/` that the manifest lists (display, raw, intermediates, transcripts).
 *   Its path names the model, so it is served only to unlocked visitors.
 */
export type MediaClass = "vote" | "neutral" | "labelled";

const VOTE_PATH = /^[vz]\/([0-9a-f]{20})\.webp$/;

interface KnownPaths {
  neutral: Set<string>;
  labelled: Set<string>;
}
const known = new WeakMap<Manifest, KnownPaths>();

function knownPaths(manifest: Manifest): KnownPaths {
  let paths = known.get(manifest);
  if (!paths) {
    const neutral = new Set<string>(manifest.targets.flatMap((t) => t.rawPreviews));
    const labelled = new Set<string>(Object.values(manifest.transcripts));
    for (const run of manifest.runs) {
      if (run.hero) neutral.add(run.hero);
      for (const rel of [run.display, run.raw, ...run.intermediates]) if (rel) labelled.add(rel);
    }
    paths = { neutral, labelled };
    known.set(manifest, paths);
  }
  return paths;
}

/** What kind of media `rel` is, or null if it is not a file the manifest or vote index lists. */
export function classifyMedia(manifest: Manifest, index: VoteIndex, rel: string): MediaClass | null {
  const vote = VOTE_PATH.exec(rel);
  if (vote) return Object.hasOwn(index, vote[1]) ? "vote" : null;
  const { neutral, labelled } = knownPaths(manifest);
  if (labelled.has(rel)) return "labelled"; // checked first: a labelled path is never served as neutral
  if (neutral.has(rel)) return "neutral";
  return null;
}

/** URL path segments as a media path, or null if any segment could step outside the media root. */
export function mediaPath(segments: string[]): string | null {
  if (segments.length === 0) return null;
  for (const segment of segments) {
    if (segment === "" || segment === "." || segment === ".." || /[/\\\0]/.test(segment)) return null;
  }
  return segments.join("/");
}

function mediaDir(): string {
  return process.env.SITE_MEDIA_DIR ?? path.join(process.cwd(), "media");
}

export interface MediaFile {
  /** The file's bytes, read as they are sent: never buffered whole (function responses are size-capped). */
  stream: ReadableStream<Uint8Array>;
  size: number;
}

/** The file as a stream with its size, or null if it is not a file inside the media root. */
export async function openMedia(rel: string): Promise<MediaFile | null> {
  // Chosen at runtime, like data/: next.config.ts ships media/ with the media route instead.
  const root = path.resolve(/*turbopackIgnore: true*/ mediaDir());
  const file = path.resolve(/*turbopackIgnore: true*/ root, rel);
  if (!file.startsWith(root + path.sep)) return null;
  let handle: FileHandle;
  try {
    handle = await open(/*turbopackIgnore: true*/ file, "r");
  } catch (err) {
    const code = (err as NodeJS.ErrnoException).code;
    if (code === "ENOENT" || code === "ENOTDIR") return null;
    throw err;
  }
  const stat = await handle.stat();
  if (!stat.isFile()) {
    await handle.close();
    return null;
  }
  // The stream closes the handle when it ends or is cancelled.
  const stream = Readable.toWeb(handle.createReadStream()) as ReadableStream<Uint8Array>;
  return { stream, size: stat.size };
}

const CONTENT_TYPES: Record<string, string> = {
  ".webp": "image/webp",
  ".json": "application/json; charset=utf-8",
};

export const contentType = (rel: string) => CONTENT_TYPES[path.extname(rel)] ?? "application/octet-stream";
