import path from "node:path";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Row } from "./bt";
import { describeReason, heroProps, passingRuns, pickHero, targetCover, topModels } from "./content";
import { getManifest, type Manifest } from "./manifest";
import { mediaUrl } from "./media";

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

describe("pickHero", () => {
  const sequence = (n: number) => Array.from({ length: n }, (_, i) => () => (i + 0.5) / n);
  const id = (r: { model: string; target: string } | null) => r && `${r.model}/${r.target}`;

  it("picks any passing run with a hero copy, each equally likely, whoever leads", () => {
    const m = fixture();
    const picks = sequence(3).map((rng) => id(pickHero(m, rng)));
    expect(picks.sort()).toEqual([
      "claude-opus-5-5-medium/california",
      "claude-opus-5-5-medium/eagle",
      "gpt-6-2-sol-medium/california",
    ]);
    // It takes no ratings at all: the leaderboard cannot steer it.
    expect(pickHero.length).toBe(1);
  });

  it("never picks a run that did not pass, nor one without a hero copy", () => {
    const m = fixture();
    m.runs = m.runs.map((r) =>
      r.status === "pass"
        ? r.target === "eagle"
          ? { ...r, hero: undefined }
          : r
        : { ...r, hero: `h/${r.model}-${r.target}.webp` },
    );
    const picks = new Set(sequence(50).map((rng) => id(pickHero(m, rng))));
    expect([...picks].sort()).toEqual(["claude-opus-5-5-medium/california", "gpt-6-2-sol-medium/california"]);
  });

  it("returns null when nothing has passed", () => {
    const m = fixture();
    m.runs = m.runs.map((r) => ({ ...r, status: "review" as const }));
    expect(pickHero(m, () => 0)).toBeNull();
  });
});

/** The fixture with its runs and models listed in reverse, as a different models.toml order would give. */
function reordered(m: Manifest): Manifest {
  return { ...m, runs: [...m.runs].reverse(), models: [...m.models].reverse() };
}

describe("order independence", () => {
  const rngs = [0, 0.2, 0.5, 0.7, 0.99].map((x) => () => x);

  it("the hero does not follow manifest (models.toml) order", () => {
    const m = fixture();
    for (const rng of rngs) expect(pickHero(reordered(m), rng)).toEqual(pickHero(m, rng));
  });

  it("a target's cover is a random passing run's hero copy, whatever the manifest order", () => {
    const m = fixture();
    const california = m.targets[0];
    const covers = new Set(rngs.map((rng) => targetCover(m, california, rng)));
    expect([...covers].sort()).toEqual(["h/aa115f59dc51eafa0aaa.webp", "h/c86b5858929ef87d4cf4.webp"]);
    for (const rng of rngs) expect(targetCover(reordered(m), california, rng)).toBe(targetCover(m, california, rng));
  });

  it("a target with no passing hero copy falls back to its raw frame", () => {
    const m = fixture();
    m.runs = m.runs.map((r) => ({ ...r, status: r.target === "eagle" ? ("review" as const) : r.status }));
    expect(targetCover(m, m.targets[1], () => 0.5)).toBe("targets/eagle/raw-L.webp");
    expect(targetCover(m, { ...m.targets[1], rawPreviews: [] }, () => 0.5)).toBeNull();
  });
});

describe("heroProps", () => {
  it("uses only the model-neutral hero path", () => {
    const m = fixture();
    const run = pickHero(m, () => 0)!;
    const props = heroProps(m, run);
    expect(props.src).toBe(mediaUrl(run.hero!));
    expect(props.caption).toBe(run.target === "eagle" ? "Eagle Nebula" : "California Nebula");
  });

  it("has no image rather than falling back to the display path", () => {
    const m = fixture();
    const { hero: _hero, ...run } = pickHero(m, () => 0)!;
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
