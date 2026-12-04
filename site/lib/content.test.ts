import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { RatingsPayload, Row } from "./bt";
import { describeReason, heroProps, passingRuns, pickHero, topModels } from "./content";
import { getManifest, type Manifest } from "./manifest";
import { mediaUrl } from "./media";

type RatingScopes = RatingsPayload["scopes"];

const FIXTURES = path.join(import.meta.dirname, "..", "test", "fixtures");

function fixture(): Manifest {
  vi.stubEnv("SITE_DATA_DIR", FIXTURES);
  // getManifest caches one shared object; tests below edit their copy.
  return structuredClone(getManifest());
}

afterEach(() => {
  vi.unstubAllEnvs();
});

const row = (model: string, rating: number, votes = 10, status?: Row["status"]): Row => ({
  model,
  rating,
  ci: [rating - 20, rating + 20],
  votes,
  ...(status ? { status } : {}),
});

describe("passingRuns", () => {
  it("keeps only pass runs, optionally for one target", () => {
    const m = fixture();
    expect(passingRuns(m).map((r) => `${r.model}/${r.target}`)).toEqual([
      "claude-opus-5-5-medium/california",
      "gpt-6-2-sol-medium/california",
      "claude-opus-5-5-medium/eagle",
    ]);
    expect(passingRuns(m, "eagle").map((r) => r.model)).toEqual(["claude-opus-5-5-medium"]);
  });
});

const scopes = (overall: Row[] | null, perTarget: Record<string, Row[]> = {}): RatingScopes | null =>
  overall === null
    ? null
    : {
        overall: { all: overall, astro: [], public: [] },
        ...Object.fromEntries(Object.entries(perTarget).map(([t, rows]) => [t, { all: rows, astro: [], public: [] }])),
      };

describe("pickHero", () => {
  it("falls back to the first passing run before any ratings exist", () => {
    const m = fixture();
    const hero = pickHero(m, null);
    expect(hero).toMatchObject({ model: "claude-opus-5-5-medium", target: "california" });
  });

  it("falls back to the first passing run while no real votes are in", () => {
    const m = fixture();
    const hero = pickHero(m, scopes([row("gpt-6-2-sol-medium", 1100, 0), row("claude-opus-5-5-medium", 900, 0)]));
    expect(hero).toMatchObject({ model: "claude-opus-5-5-medium", target: "california" });
  });

  it("uses a passing image from the top-rated model", () => {
    const m = fixture();
    const hero = pickHero(m, scopes([row("gpt-6-2-sol-medium", 1100), row("claude-opus-5-5-medium", 900)]));
    expect(hero).toMatchObject({ model: "gpt-6-2-sol-medium", target: "california", status: "pass" });
  });

  it("takes the top model's best-rated target, not just its first", () => {
    const m = fixture();
    const overall = [row("claude-opus-5-5-medium", 1100), row("gpt-6-2-sol-medium", 900)];
    const perTarget = {
      california: [row("gpt-6-2-sol-medium", 1050), row("claude-opus-5-5-medium", 950)],
      eagle: [row("claude-opus-5-5-medium", 1200), row("gpt-6-2-sol-medium", 800, 0, "review")],
    };
    expect(pickHero(m, scopes(overall, perTarget))).toMatchObject({ model: "claude-opus-5-5-medium", target: "eagle" });
    // Without per-target ratings it keeps manifest order.
    expect(pickHero(m, scopes(overall))).toMatchObject({ model: "claude-opus-5-5-medium", target: "california" });
  });

  it("skips a top model that has no passing image", () => {
    const m = fixture();
    m.runs = m.runs.map((r) => (r.model === "gpt-6-2-sol-medium" ? { ...r, status: "fail" as const } : r));
    const hero = pickHero(m, scopes([row("gpt-6-2-sol-medium", 1100), row("claude-opus-5-5-medium", 900)]));
    expect(hero?.model).toBe("claude-opus-5-5-medium");
  });

  it("returns null when nothing has passed", () => {
    const m = fixture();
    m.runs = m.runs.map((r) => ({ ...r, status: "review" as const }));
    expect(pickHero(m, null)).toBeNull();
  });
});

describe("heroProps", () => {
  it("uses only the model-neutral hero path", () => {
    const m = fixture();
    const run = pickHero(m, null)!;
    const props = heroProps(m, run);
    expect(props.src).toBe(mediaUrl(run.hero!));
    expect(props.caption).toBe("California Nebula");
  });

  it("has no image rather than falling back to the display path", () => {
    const m = fixture();
    const { hero: _hero, ...run } = pickHero(m, null)!;
    void _hero;
    const props = heroProps(m, run);
    expect(props.src).toBeNull();
    expect(JSON.stringify(props)).not.toContain(run.display);
  });
});

describe("topModels", () => {
  it("is empty before ratings or real votes exist", () => {
    const m = fixture();
    expect(topModels(m, null)).toEqual([]);
    expect(topModels(m, [row("gpt-6-2-sol-medium", 1000, 0)])).toEqual([]);
  });

  it("returns the best three manifest models in rating order with labels", () => {
    const m = fixture();
    m.models.push({ ...m.models[0], slug: "fourth", label: "Fourth" });
    const rows = [
      row("gpt-6-2-sol-medium", 1120),
      row("retired-model", 1110),
      row("claude-opus-5-5-medium", 1040),
      row("fourth", 990),
      row("kimi-k3-1-pro-medium", 850),
    ];
    const top = topModels(m, rows);
    expect(top.map((t) => [t.model.label, t.rating])).toEqual([
      ["GPT-6.2 Sol", 1120],
      ["Claude Opus 5.5", 1040],
      ["Fourth", 990],
    ]);
    expect(top[0].model.lab).toBe("OpenAI");
  });
});

describe("describeReason", () => {
  const models = [
    { slug: "gpt-6-2-sol-medium", label: "GPT-6.2 Sol" },
    { slug: "claude-opus-5-5-medium", label: "Claude Opus 5.5" },
  ];

  it("names the model an image was copied from", () => {
    expect(describeReason("copy_of:model:gpt-6-2-sol-medium", models)).toBe(
      "Near-duplicate of GPT-6.2 Sol's image of this target.",
    );
  });

  it("does not name the photographer's file", () => {
    expect(describeReason("copy_of:photographer:eagle_final.png", models)).toBe(
      "Near-duplicate of the photographer's own processed image.",
    );
  });

  it("describes copy matches against other models as under human review", () => {
    expect(describeReason("copy_match:model:gpt-6-2-sol-medium", models)).toBe(
      "Very close to GPT-6.2 Sol's image of this target; a human is reviewing it.",
    );
    expect(describeReason("copy_high:model:claude-opus-5-5-medium", models)).toBe(
      "Quite similar to Claude Opus 5.5's image of this target; a human is reviewing it.",
    );
    // An unknown model slug falls back to the slug rather than hiding the reason.
    expect(describeReason("copy_match:model:other-slug", models)).toMatch(/^Very close to other-slug's image/);
  });

  it("describes copies of published results and photographer files without naming them", () => {
    expect(describeReason("copy_of:published:gpt-6-2-sol-medium", models)).toBe(
      "Near-duplicate of a previously published result.",
    );
    expect(describeReason("copy_high:published:gpt-6-2-sol-medium", models)).toMatch(
      /previously published result; a human is reviewing/,
    );
    expect(describeReason("copy_high:photographer:eagle_final.png", models)).toMatch(
      /photographer's own processed image; a human is reviewing/,
    );
    for (const code of ["copy_of:published:gpt-6-2-sol-medium", "copy_high:published:gpt-6-2-sol-medium"]) {
      expect(describeReason(code, models)).not.toMatch(/GPT|sol/i);
    }
  });

  it("explains star position and resolution reasons", () => {
    expect(describeReason("star_positions_off", models)).toMatch(/stars sit too far/i);
    expect(describeReason("resolution_low", models)).toMatch(/fewer pixels/i);
  });

  it("explains star, structure and transcript reasons in plain words", () => {
    expect(describeReason("star_match_failed", models)).toMatch(/stars could not be matched/i);
    expect(describeReason("recall_low", models)).toMatch(/reference stars/i);
    expect(describeReason("precision_low", models)).toMatch(/not in the raw data/i);
    expect(describeReason("structure_low", models)).toMatch(/structure/i);
    expect(describeReason("structure_unavailable", models)).toMatch(/could not be measured/i);
    expect(describeReason("recall_unavailable", models)).toMatch(/could not be measured/i);
    expect(describeReason("precision_unavailable", models)).toMatch(/could not be measured/i);
    expect(describeReason("compare_unavailable:model:gpt-6-2-sol-medium", models)).toMatch(/could not be read/i);
    expect(describeReason("flag:image_download", models)).toMatch(/downloaded an image/i);
    expect(describeReason("flag:results_url", models)).toMatch(/published results/i);
    expect(describeReason("flag:generative_model", models)).toMatch(/generative/i);
    expect(describeReason("not_checked", models)).toMatch(/not been run/i);
  });

  it("passes unknown codes through rather than hiding them", () => {
    expect(describeReason("something_new", models)).toBe("something_new");
  });
});
