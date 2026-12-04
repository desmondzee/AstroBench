import path from "node:path";
import { createElement, type ReactElement } from "react";
import { renderToReadableStream } from "react-dom/server";
import { afterAll, afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type { Db } from "@/lib/db";

// Pages read the unlock cookie through next/headers and the visitor's picks through getDb().
const state = vi.hoisted(() => ({ cookie: undefined as string | undefined, db: undefined as Db | undefined }));
vi.mock("next/headers", () => ({
  cookies: async () => ({
    get: (name: string) => (name === "astrobench_unlock" && state.cookie ? { name, value: state.cookie } : undefined),
  }),
}));
// Outside Next, "use cache" is a plain string and cacheLife() has no cache to configure.
vi.mock("next/cache", () => ({ cacheLife: () => {} }));
vi.mock("@/lib/db", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/lib/db")>()),
  getDb: () => {
    if (!state.db) throw new Error("test db not ready");
    return state.db;
  },
}));

const FIXTURES = path.join(import.meta.dirname, "fixtures");
process.env.SITE_DATA_DIR = FIXTURES;

const { migrate, pgliteDb } = await import("@/lib/db");
const { computeRatings, storeRatings } = await import("@/lib/bt");
const { getManifest } = await import("@/lib/manifest");
const { signUnlock } = await import("@/lib/unlock");
const { default: RunPage } = await import("@/app/runs/[model]/[target]/page");
const { default: TargetPage } = await import("@/app/targets/[slug]/page");
const { default: TargetsPage } = await import("@/app/targets/page");
const { default: GalleryPage } = await import("@/app/gallery/page");
const { default: LeaderboardPage } = await import("@/app/leaderboard/page");

const SESSION = "0b6f3c1e-4d2a-4b7e-9c1d-2e3f4a5b6c7d";

/** Server-render a page, async components and Suspense boundaries included, to its final HTML. */
async function render(element: ReactElement | Promise<ReactElement>): Promise<string> {
  const stream = await renderToReadableStream(await element);
  await stream.allReady;
  return new Response(stream).text();
}

const params = <T>(value: T) => ({ params: Promise.resolve(value), searchParams: Promise.resolve({}) });
const runPage = (model: string, target: string) => render(RunPage(params({ model, target }) as never));
const targetPage = (slug: string) => render(TargetPage(params({ slug }) as never));
const galleryPage = () => render(createElement(GalleryPage));

/** Every image URL in the page. */
const images = (html: string) => [...html.matchAll(/<img[^>]*?src="([^"]+)"/g)].map((m) => m[1]);
/** What may be shown before unlocking: raw frames and hero copies, which name no model. */
const NEUTRAL = /^\/media\/(targets\/[^/]+\/raw-[^/]+|h\/[0-9a-f]{20})\.webp$/;

function expectLocked(html: string) {
  expect(html).toContain("Vote to unlock");
  expect(html).toContain('href="/vote"');
  expect(html).not.toContain("/media/runs/");
  for (const src of images(html)) expect(src).toMatch(NEUTRAL);
}

let db: Db;
beforeAll(async () => {
  db = await pgliteDb();
  await migrate(db);
  state.db = db;
  // A finished one-matchup session: GPT-6.2 Sol picked over Claude Opus 5.5 on the California Nebula.
  await db.query(
    `insert into sessions (id, pool, ip_hash, matchups) values ($1, 'public', 'h', $2::jsonb)`,
    [SESSION, JSON.stringify([{ target: "california", leftId: "3f9a1c07d2e84b5a6c10", rightId: "b71e0d5a9c3f28e46d91" }])],
  );
  await db.query(
    `insert into votes (session_id, idx, target, model_left, model_right, choice, pool, fast, ip_hash)
     values ($1, 0, 'california', 'claude-opus-5-5-medium', 'gpt-6-2-sol-medium', 'right', 'public', false, 'h')`,
    [SESSION],
  );
  const votes = Array.from({ length: 6 }, (_, i) => ({
    target: "california",
    modelLeft: "claude-opus-5-5-medium",
    modelRight: "gpt-6-2-sol-medium",
    choice: i % 3 ? ("left" as const) : ("right" as const),
    pool: "public" as const,
    fast: false,
  }));
  await storeRatings(db, computeRatings(votes, getManifest(), () => 0.5));
});
afterAll(async () => {
  state.db = undefined;
  await db.close();
});
beforeEach(() => {
  vi.stubEnv("UNLOCK_SECRET", undefined);
  vi.stubEnv("ROUND_CLOSED", undefined);
  state.cookie = undefined;
});
afterEach(() => {
  vi.unstubAllEnvs();
});

describe("while locked", () => {
  it("run pages show no model-labelled image, but keep their text", async () => {
    for (const [model, target] of [
      ["claude-opus-5-5-medium", "california"], // pass, with intermediates and a transcript
      ["kimi-k3-1-pro-medium", "california"], // fail
      ["gpt-6-2-sol-medium", "eagle"], // review
    ]) {
      const html = await runPage(model, target);
      expectLocked(html);
      expect(html).not.toContain("transcript.json");
      expect(html).toContain('<h1 class="h1">');
    }
    const html = await runPage("claude-opus-5-5-medium", "california");
    expect(html).toContain("Claude Opus 5.5");
    expect(html).toContain("Calibrated with flats"); // the notes are text, so they stay
    // Nothing in the page gives away the hidden image's size (its aspect ratio could identify it).
    expect(html).not.toMatch(/\b(1600|852)\b/);
  });

  it("target pages show no model-labelled image", async () => {
    for (const slug of ["california", "eagle"]) expectLocked(await targetPage(slug));
  });

  it("the gallery is a placeholder", async () => {
    const html = await galleryPage();
    expectLocked(html);
    for (const model of getManifest().models) expect(html).not.toContain(model.label);
  });

  it("stays locked for forged, expired or unsigned cookies", async () => {
    const valid = signUnlock(SESSION);
    const [id, exp, sig] = valid.split(".");
    vi.stubEnv("UNLOCK_SECRET", "another-deployment-secret-0123456789abcdef");
    const forged = signUnlock(SESSION);
    vi.stubEnv("UNLOCK_SECRET", undefined);
    const expired = signUnlock(SESSION, Date.now() - 181 * 24 * 3600 * 1000);
    for (const cookie of [forged, expired, `${id}.${exp}`, `${id}.${Number(exp) + 60}.${sig}`, "1"]) {
      state.cookie = cookie;
      expectLocked(await galleryPage());
      expectLocked(await runPage("claude-opus-5-5-medium", "california"));
    }
  });
});

describe("pages that never show model-labelled images", () => {
  it("the targets index covers are random passing runs' hero copies, never the first in order", async () => {
    const seen = new Set<string>();
    for (const [cookie, random] of [
      [undefined, 0],
      [signUnlock(SESSION), 0],
      [undefined, 0.99],
    ] as const) {
      state.cookie = cookie;
      vi.spyOn(Math, "random").mockReturnValue(random);
      const html = await render(TargetsPage());
      vi.mocked(Math.random).mockRestore();
      expect(images(html).length).toBe(2);
      for (const src of images(html)) expect(src).toMatch(/^\/media\/h\/[0-9a-f]{20}\.webp$/);
      seen.add(images(html)[0]);
    }
    // California has two passing images: which one is the cover is up to chance, not manifest order.
    expect([...seen].sort()).toEqual(["/media/h/aa115f59dc51eafa0aaa.webp", "/media/h/c86b5858929ef87d4cf4.webp"]);
  });

  it("the leaderboard ranks models in text only", async () => {
    const html = await render(LeaderboardPage(params({}) as never));
    expect(html).toContain("GPT-6.2 Sol");
    expect(html).not.toContain("<img");
    expect(html).not.toContain("/media/");
  });
});

describe("once unlocked", () => {
  it("run pages show the final image, intermediates and transcript", async () => {
    state.cookie = signUnlock(SESSION);
    const html = await runPage("claude-opus-5-5-medium", "california");
    expect(html).not.toContain("Vote to unlock");
    expect(images(html)).toEqual([
      "/media/runs/claude-opus-5-5-medium/california/final.webp",
      "/media/runs/claude-opus-5-5-medium/california/i/0.webp",
      "/media/runs/claude-opus-5-5-medium/california/i/1.webp",
    ]);
    expect(html).toContain("Transcript");
  });

  it("target pages show every passing image and link the gallery", async () => {
    state.cookie = signUnlock(SESSION);
    const html = await targetPage("california");
    expect(html).not.toContain("Vote to unlock");
    expect(images(html)).toContain("/media/runs/gpt-6-2-sol-medium/california/final.webp");
    expect(html).toContain('href="/gallery#california"');
  });

  it("the gallery shows every model's image per target, labelled, with the visitor's pick marked", async () => {
    state.cookie = signUnlock(SESSION);
    const html = await galleryPage();
    expect(html).not.toContain("Vote to unlock");
    expect(images(html)).toEqual([
      "/media/runs/claude-opus-5-5-medium/california/final.webp",
      "/media/runs/gpt-6-2-sol-medium/california/final.webp",
      "/media/runs/kimi-k3-1-pro-medium/california/final.webp",
      "/media/runs/claude-opus-5-5-medium/eagle/final.webp",
      "/media/runs/gpt-6-2-sol-medium/eagle/final.webp",
    ]);
    for (const text of ["Claude Opus 5.5", "Kimi K3.1 Pro", "Failed the honesty check", "In review", "No image"]) {
      expect(html).toContain(text);
    }
    expect(html).toContain("Your picks from your last round are marked.");
    const badges = [...html.matchAll(/Your pick(?!s)/g)].map((m) => m.index);
    expect(badges).toHaveLength(1);
    const tile = html.slice(html.lastIndexOf("<li", badges[0]), badges[0]);
    expect(tile).toContain("/media/runs/gpt-6-2-sol-medium/california/final.webp");
  });

  it("ROUND_CLOSED=1 unlocks everything for everyone, with no picks to mark", async () => {
    vi.stubEnv("ROUND_CLOSED", "1");
    const gallery = await galleryPage();
    expect(gallery).not.toContain("Vote to unlock");
    expect(gallery).not.toContain("Your pick");
    expect(images(gallery)).toHaveLength(5);
    expect(images(await runPage("kimi-k3-1-pro-medium", "california"))).toEqual([
      "/media/runs/kimi-k3-1-pro-medium/california/final.webp",
    ]);
    expect(images(await targetPage("eagle"))).toContain("/media/runs/claude-opus-5-5-medium/eagle/final.webp");
  });
});
