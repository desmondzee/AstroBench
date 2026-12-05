import path from "node:path";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import { heroProps, pickHero } from "@/lib/content";
import { getManifest, type Manifest } from "@/lib/manifest";
import HomeHero from "./HomeHero";

const FIXTURES = path.join(import.meta.dirname, "..", "test", "fixtures");

function fixture(): Manifest {
  vi.stubEnv("SITE_DATA_DIR", FIXTURES);
  return structuredClone(getManifest());
}

afterEach(() => {
  vi.unstubAllEnvs();
});

function render(manifest: Manifest, rng: () => number): string {
  return renderToStaticMarkup(createElement(HomeHero, heroProps(manifest, pickHero(manifest, rng))));
}

describe("home hero markup", () => {
  it("never names a model or links a run, whichever run is picked", () => {
    const m = fixture();
    for (const rng of [0, 0.4, 0.99].map((x) => () => x)) {
      const html = render(m, rng);
      expect(html).toContain("Start voting");
      expect(html).toMatch(/src="\/media\/h\/[0-9a-f]{20}\.webp"/);
      for (const model of m.models) {
        expect(html).not.toContain(model.slug);
        expect(html).not.toContain(model.label);
      }
      expect(html).not.toContain("runs/");
    }
  });

  it("renders the line and the action without an image when the run has no neutral copy", () => {
    const m = fixture();
    m.runs = m.runs.map(({ hero: _hero, ...r }) => (void _hero, r));
    const html = render(m, () => 0);
    expect(html).not.toContain("<img");
    expect(html).toContain("Astrophotos processed by AI agents from the same raw data");
    expect(html).toContain('href="/vote"');
  });
});
