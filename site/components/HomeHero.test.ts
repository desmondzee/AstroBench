import path from "node:path";
import { createElement } from "react";
import { renderToStaticMarkup } from "react-dom/server";
import { afterEach, describe, expect, it, vi } from "vitest";
import type { Row } from "@/lib/bt";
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

const row = (model: string, rating: number): Row => ({ model, rating, ci: [rating - 9, rating + 9], votes: 50 });

function render(manifest: Manifest, overall: Row[] | null): string {
  const scopes = overall && { overall: { all: overall, astro: [], public: [] } };
  return renderToStaticMarkup(createElement(HomeHero, heroProps(manifest, pickHero(manifest, scopes))));
}

describe("home hero markup", () => {
  it("never names a model, whichever run is picked", () => {
    const m = fixture();
    const orders = [null, ...m.models.map((top) => [row(top.slug, 1100), ...m.models.map((x) => row(x.slug, 900))])];
    for (const overall of orders) {
      const html = render(m, overall);
      expect(html).toContain("Start voting");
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
    const html = render(m, null);
    expect(html).not.toContain("<img");
    expect(html).toContain("You judge.");
    expect(html).toContain('href="/vote"');
  });
});
