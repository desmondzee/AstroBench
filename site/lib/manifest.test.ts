import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { getManifest, getVoteIndex } from "./manifest";
import { mediaUrl } from "./media";

const FIXTURES = path.join(import.meta.dirname, "..", "test", "fixtures");

afterEach(() => {
  vi.unstubAllEnvs();
});

describe("getManifest", () => {
  it("parses the fixture manifest", () => {
    vi.stubEnv("SITE_DATA_DIR", FIXTURES);
    const m = getManifest();

    expect(m.targets.map((t) => t.slug)).toEqual(["california", "eagle"]);
    expect(m.models.find((x) => x.slug === "claude-opus-5-5-medium")).toMatchObject({
      label: "Claude Opus 5.5",
      lab: "Anthropic",
      estCostUsd: 7.55,
      exitStatus: "complete",
    });
    const run = m.runs.find((r) => r.model === "gpt-6-2-sol-medium" && r.target === "eagle");
    expect(run?.status).toBe("review");
    expect(m.runs.map((r) => r.status)).toContain("missing");
    expect(m.instructionMd).toMatch(/^# Task/);
    expect(m.transcripts["kimi-k3-1-pro-medium"]).toBe("runs/kimi-k3-1-pro-medium/transcript.json");
  });

  it("returns the same object on repeated calls (read once)", () => {
    vi.stubEnv("SITE_DATA_DIR", FIXTURES);
    expect(getManifest()).toBe(getManifest());
  });

  it("throws a clear error telling you to run `astrobench publish build` when data is missing", () => {
    const empty = mkdtempSync(path.join(tmpdir(), "astrobench-site-"));
    try {
      vi.stubEnv("SITE_DATA_DIR", empty);
      expect(() => getManifest()).toThrow(/manifest\.json[\s\S]*astrobench publish build/);
      expect(() => getVoteIndex()).toThrow(/vote-index\.json[\s\S]*astrobench publish build/);
    } finally {
      rmSync(empty, { recursive: true });
    }
  });
});

describe("getVoteIndex", () => {
  it("maps opaque ids to model, target and size", () => {
    vi.stubEnv("SITE_DATA_DIR", FIXTURES);
    const index = getVoteIndex();

    expect(Object.keys(index)).toHaveLength(3);
    expect(index["e0c4a8f26b1d97350a2e"]).toEqual({
      model: "claude-opus-5-5-medium",
      target: "eagle",
      w: 2560,
      h: 1512,
    });
  });
});

describe("mediaUrl", () => {
  it("prefixes /media by default", () => {
    vi.stubEnv("NEXT_PUBLIC_MEDIA_BASE_URL", undefined);
    expect(mediaUrl("v/abc.webp")).toBe("/media/v/abc.webp");
  });

  it("handles leading slashes on the path", () => {
    vi.stubEnv("NEXT_PUBLIC_MEDIA_BASE_URL", undefined);
    expect(mediaUrl("/v/abc.webp")).toBe("/media/v/abc.webp");
    expect(mediaUrl("//runs/m/t/final.webp")).toBe("/media/runs/m/t/final.webp");
  });

  it("uses NEXT_PUBLIC_MEDIA_BASE_URL with or without a trailing slash", () => {
    vi.stubEnv("NEXT_PUBLIC_MEDIA_BASE_URL", "https://media.example.org/r1/");
    expect(mediaUrl("/z/abc.webp")).toBe("https://media.example.org/r1/z/abc.webp");
    vi.stubEnv("NEXT_PUBLIC_MEDIA_BASE_URL", "https://media.example.org/r1");
    expect(mediaUrl("z/abc.webp")).toBe("https://media.example.org/r1/z/abc.webp");
  });
});
