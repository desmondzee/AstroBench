import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import { galleryTargets } from "./gallery";
import { getManifest } from "./manifest";
import type { Pick } from "./sessions";

const FIXTURES = path.join(import.meta.dirname, "..", "test", "fixtures");

afterEach(() => {
  vi.unstubAllEnvs();
});

function manifest() {
  vi.stubEnv("SITE_DATA_DIR", FIXTURES);
  return getManifest();
}

describe("galleryTargets", () => {
  it("lists every model's image per target, passing ones first, labelled with model and status", () => {
    const [california, eagle] = galleryTargets(manifest(), []);
    expect(california.slug).toBe("california");
    expect(california.name).toBe("California Nebula (NGC 1499)");
    expect(california.images.map((i) => [i.label, i.status])).toEqual([
      ["Claude Opus 5.5", "pass"],
      ["GPT-6.2 Sol", "pass"],
      ["Kimi K3.1 Pro", "fail"],
    ]);
    expect(california.images[0]).toMatchObject({
      model: "claude-opus-5-5-medium",
      lab: "Anthropic",
      statusLabel: "Passed the honesty check",
      src: "/media/runs/claude-opus-5-5-medium/california/final.webp",
      width: 1600,
      height: 852,
      href: "/runs/claude-opus-5-5-medium/california",
      picks: 0,
    });
    expect(eagle.images.map((i) => [i.model, i.status, i.src])).toEqual([
      ["claude-opus-5-5-medium", "pass", "/media/runs/claude-opus-5-5-medium/eagle/final.webp"],
      ["gpt-6-2-sol-medium", "review", "/media/runs/gpt-6-2-sol-medium/eagle/final.webp"],
      ["kimi-k3-1-pro-medium", "missing", null],
    ]);
  });

  it("counts the visitor's own picks per target and model, ignoring skips", () => {
    const picks: Pick[] = [
      { target: "california", chosenModel: "gpt-6-2-sol-medium", otherModel: "claude-opus-5-5-medium", choice: "left" },
      { target: "california", chosenModel: "gpt-6-2-sol-medium", otherModel: "kimi-k3-1-pro-medium", choice: "right" },
      { target: "eagle", chosenModel: "claude-opus-5-5-medium", otherModel: "gpt-6-2-sol-medium", choice: "skip" },
      { target: "eagle", chosenModel: "gpt-6-2-sol-medium", otherModel: "claude-opus-5-5-medium", choice: "left" },
    ];
    const byKey = Object.fromEntries(
      galleryTargets(manifest(), picks).flatMap((t) => t.images.map((i) => [`${t.slug}/${i.model}`, i.picks])),
    );
    expect(byKey).toEqual({
      "california/claude-opus-5-5-medium": 0,
      "california/gpt-6-2-sol-medium": 2,
      "california/kimi-k3-1-pro-medium": 0,
      "eagle/claude-opus-5-5-medium": 0,
      "eagle/gpt-6-2-sol-medium": 1,
      "eagle/kimi-k3-1-pro-medium": 0,
    });
  });
});
