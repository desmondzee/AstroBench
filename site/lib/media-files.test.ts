import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterAll, afterEach, beforeAll, describe, expect, it, vi } from "vitest";
import { GET, HEAD } from "../app/media/[...path]/route";
import { getManifest, getVoteIndex } from "./manifest";
import { classifyMedia } from "./media-files";
import { signUnlock, UNLOCK_COOKIE } from "./unlock";

const FIXTURES = path.join(import.meta.dirname, "..", "test", "fixtures");
const SESSION = "0b6f3c1e-4d2a-4b7e-9c1d-2e3f4a5b6c7d";

const VOTE = ["v/3f9a1c07d2e84b5a6c10.webp", "z/3f9a1c07d2e84b5a6c10.webp"];
const NEUTRAL = ["h/c86b5858929ef87d4cf4.webp", "targets/california/raw-H.webp"];
const LABELLED = [
  "runs/claude-opus-5-5-medium/california/final.webp",
  "runs/claude-opus-5-5-medium/california/raw.webp",
  "runs/claude-opus-5-5-medium/california/i/1.webp",
  "runs/kimi-k3-1-pro-medium/california/final.webp", // a failed run's image names its model too
  "runs/gpt-6-2-sol-medium/transcript.json",
];

const BIG = "v/b71e0d5a9c3f28e46d91.webp";
const BIG_BYTES = 5 * 1024 * 1024;

let media: string;
beforeAll(() => {
  media = mkdtempSync(path.join(tmpdir(), "astrobench-media-"));
  for (const rel of [...VOTE, ...NEUTRAL, ...LABELLED, ".build-state.json", "v/0000000000aaaaaaaaaa.webp"]) {
    mkdirSync(path.dirname(path.join(media, rel)), { recursive: true });
    writeFileSync(path.join(media, rel), `bytes of ${rel}`);
  }
  // Bigger than a buffered Vercel function response may be (about 4.5 MB): it has to be streamed.
  writeFileSync(path.join(media, BIG), Buffer.alloc(BIG_BYTES, 7));
  // Outside the media root, but next to it: must never be reachable.
  writeFileSync(path.join(media, "..", "astrobench-secret.json"), "secret");
});
afterAll(() => {
  rmSync(media, { recursive: true });
  rmSync(path.join(media, "..", "astrobench-secret.json"));
});
afterEach(() => {
  vi.unstubAllEnvs();
});

function env() {
  vi.stubEnv("SITE_DATA_DIR", FIXTURES);
  vi.stubEnv("SITE_MEDIA_DIR", media);
  vi.stubEnv("ROUND_CLOSED", undefined);
  vi.stubEnv("UNLOCK_SECRET", undefined);
}

function get(rel: string | string[], cookie?: string) {
  const segments = Array.isArray(rel) ? rel : rel.split("/");
  const req = new Request(`http://test/media/${segments.join("/")}`, {
    headers: cookie ? { cookie: `theme=dark; ${UNLOCK_COOKIE}=${cookie}` } : {},
  });
  return GET(req, { params: Promise.resolve({ path: segments }) });
}

describe("classifyMedia", () => {
  it("sorts known manifest paths into vote, neutral and labelled, and nothing else", () => {
    env();
    const [manifest, index] = [getManifest(), getVoteIndex()];
    for (const rel of VOTE) expect(classifyMedia(manifest, index, rel), rel).toBe("vote");
    for (const rel of NEUTRAL) expect(classifyMedia(manifest, index, rel), rel).toBe("neutral");
    for (const rel of LABELLED) expect(classifyMedia(manifest, index, rel), rel).toBe("labelled");
    for (const rel of ["v/0000000000aaaaaaaaaa.webp", ".build-state.json", "runs/x/y/final.webp", "", "v/"]) {
      expect(classifyMedia(manifest, index, rel), rel).toBeNull();
    }
  });
});

describe("GET /media/[...path]", () => {
  it("serves vote images to anyone, cacheable", async () => {
    env();
    for (const rel of VOTE) {
      const res = await get(rel);
      expect(res.status, rel).toBe(200);
      expect(res.headers.get("content-type")).toBe("image/webp");
      expect(res.headers.get("cache-control")).toBe("public, max-age=3600, immutable");
      expect(await res.text()).toBe(`bytes of ${rel}`);
    }
  });

  it("serves model-neutral media (hero copies, raw previews) to anyone", async () => {
    env();
    for (const rel of NEUTRAL) {
      const res = await get(rel);
      expect(res.status, rel).toBe(200);
      expect(res.headers.get("cache-control")).toMatch(/^public/);
    }
  });

  it("hides model-labelled media until the visitor has voted", async () => {
    env();
    for (const rel of LABELLED) {
      const res = await get(rel);
      expect(res.status, rel).toBe(404);
      // A 404 a CDN kept would hide the file from visitors who have since unlocked it.
      expect(res.headers.get("cache-control")).toBe("private, no-store");
      expect(await res.text()).not.toContain("bytes of");
    }
  });

  it("serves model-labelled media with a valid unlock cookie, never cacheable by a CDN", async () => {
    env();
    const cookie = signUnlock(SESSION);
    for (const rel of LABELLED) {
      const res = await get(rel, cookie);
      expect(res.status, rel).toBe(200);
      expect(res.headers.get("cache-control")).toBe("private, no-store");
      expect(await res.text()).toBe(`bytes of ${rel}`);
    }
    const transcript = await get(LABELLED.at(-1)!, cookie);
    expect(transcript.headers.get("content-type")).toBe("application/json; charset=utf-8");
  });

  it("keeps model-labelled media hidden for forged, expired or unsigned cookies", async () => {
    env();
    const valid = signUnlock(SESSION);
    const [id, exp, sig] = valid.split(".");
    const expired = signUnlock(SESSION, Date.now() - 181 * 24 * 3600 * 1000);
    vi.stubEnv("UNLOCK_SECRET", "another-deployment-secret-0123456789abcdef");
    const forged = signUnlock(SESSION);
    vi.stubEnv("UNLOCK_SECRET", undefined);
    for (const cookie of [forged, expired, `${id}.${exp}`, `${id}.${Number(exp) + 1}.${sig}`, "1", "true"]) {
      expect((await get(LABELLED[0], cookie)).status, cookie).toBe(404);
    }
  });

  it("unlocks model-labelled media for everyone once the round is closed", async () => {
    env();
    vi.stubEnv("ROUND_CLOSED", "1");
    for (const rel of LABELLED) expect((await get(rel)).status, rel).toBe(200);
  });

  it("rejects unknown paths and path traversal, even when unlocked", async () => {
    env();
    vi.stubEnv("ROUND_CLOSED", "1");
    const cookie = signUnlock(SESSION);
    for (const segments of [
      ["..", "astrobench-secret.json"],
      ["runs", "..", "..", "astrobench-secret.json"],
      ["runs", "claude-opus-5-5-medium", "california", "..", "..", "..", "..", "data", "manifest.json"],
      ["runs", "claude-opus-5-5-medium/california/final.webp"],
      ["runs", "claude-opus-5-5-medium", "california", "final.webp\0"],
      ["runs\\claude-opus-5-5-medium\\california\\final.webp"],
      ["%2e%2e", "astrobench-secret.json"],
      ["", "v", "3f9a1c07d2e84b5a6c10.webp"],
      [".", "v", "3f9a1c07d2e84b5a6c10.webp"],
      [".build-state.json"],
      ["v", "0000000000aaaaaaaaaa.webp"], // on disk, but not in the vote index
      ["runs", "kimi-k3-1-pro-medium", "eagle", "final.webp"], // a missing run has no image
      [],
    ]) {
      const res = await get(segments, cookie);
      expect(res.status, segments.join("|")).toBe(404);
      expect(await res.text()).not.toMatch(/bytes of|secret/);
    }
  });

  it("streams files with their length instead of buffering them", async () => {
    env();
    const res = await get(BIG);
    expect(res.status).toBe(200);
    expect(res.headers.get("content-length")).toBe(String(BIG_BYTES));
    const reader = res.body!.getReader();
    const first = await reader.read();
    expect(first.value!.byteLength).toBeLessThan(BIG_BYTES); // arrives in chunks, not one buffer
    let total = first.value!.byteLength;
    for (let chunk = await reader.read(); !chunk.done; chunk = await reader.read()) total += chunk.value.byteLength;
    expect(total).toBe(BIG_BYTES);

    const head = await HEAD(new Request(`http://test/media/${BIG}`, { method: "HEAD" }), {
      params: Promise.resolve({ path: BIG.split("/") }),
    });
    expect([head.status, head.headers.get("content-length"), head.body]).toEqual([200, String(BIG_BYTES), null]);

    const small = await get(VOTE[0]);
    expect(small.headers.get("content-length")).toBe(String(`bytes of ${VOTE[0]}`.length));
  });

  it("is 404 for a known path whose file is missing", async () => {
    env();
    vi.stubEnv("ROUND_CLOSED", "1");
    expect((await get("runs/gpt-6-2-sol-medium/eagle/final.webp")).status).toBe(404);
    expect((await get("v/e0c4a8f26b1d97350a2e.webp")).status).toBe(404);
  });
});
