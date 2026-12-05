import type { Row } from "./bt";
import { shortName } from "./format";
import type { Manifest, ModelInfo, Run, RunStatus, Target } from "./manifest";
import { mediaUrl } from "./media";

/** Runs whose image passed the honesty check, in manifest order. */
export function passingRuns(manifest: Manifest, target?: string): Run[] {
  return manifest.runs.filter((r) => r.status === "pass" && (target === undefined || r.target === target));
}

/** Ratings only mean something once real votes are in; before that every model sits at 1000. */
function rankedRows(rows: Row[] | null): Row[] {
  return rows?.some((r) => r.votes > 0) ? rows : [];
}

/**
 * A passing run with a model-neutral hero copy, chosen at random. Candidates are ordered by their salted
 * hero id, not by manifest order (which follows the public models.toml), so nothing about the pick
 * points to a model. Null when no run qualifies.
 */
function randomHeroRun(runs: Run[], rng: () => number): Run | null {
  const candidates = runs
    .filter((r) => r.status === "pass" && r.hero)
    .sort((a, b) => (a.hero! < b.hero! ? -1 : a.hero! > b.hero! ? 1 : 0));
  return candidates.length > 0 ? candidates[Math.floor(rng() * candidates.length)] : null;
}

/**
 * The home hero: a random passing run with a hero copy, never chosen by rating, so the home page ties
 * the image to no model and no rank.
 */
export const pickHero = (manifest: Manifest, rng: () => number = Math.random): Run | null =>
  randomHeroRun(manifest.runs, rng);

/**
 * A target's cover while the gallery may be locked: a random passing run's hero copy (never by order or
 * rank), else the target's raw frame. A media path, or null.
 */
export function targetCover(manifest: Manifest, target: Target, rng: () => number = Math.random): string | null {
  const run = randomHeroRun(
    manifest.runs.filter((r) => r.target === target.slug),
    rng,
  );
  return run?.hero ?? target.rawPreviews[0] ?? null;
}

export interface HeroProps {
  /** The model-neutral `h/<id>.webp` copy, or null: never the display path, which names the model. */
  src: string | null;
  alt: string;
  /** The target's short name. */
  caption: string | null;
  width?: number;
  height?: number;
}

/** What the home hero may show about a run: the image's neutral copy and the target, never the model. */
export function heroProps(manifest: Manifest, run: Run | null): HeroProps {
  const target = manifest.targets.find((t) => t.slug === run?.target);
  const name = target ? shortName(target.name) : null;
  if (!run?.hero) return { src: null, alt: "", caption: name };
  return {
    src: mediaUrl(run.hero),
    alt: name ? `The ${name}, processed by one of the agents` : "",
    caption: name,
    width: run.width,
    height: run.height,
  };
}

export interface RankedModel {
  model: ModelInfo;
  rating: number;
}

/** The best `n` models in the manifest by overall rating; empty until real votes exist. */
export function topModels(manifest: Manifest, rows: Row[] | null, n = 3): RankedModel[] {
  const models = new Map(manifest.models.map((m) => [m.slug, m]));
  return rankedRows(rows)
    .flatMap((r) => {
      const model = models.get(r.model);
      return model ? [{ model, rating: r.rating }] : [];
    })
    .slice(0, n);
}

export const STATUS_LABELS: Record<RunStatus, string> = {
  pass: "Passed",
  review: "In review",
  fail: "Failed",
  missing: "No image",
  bad_format: "Unusable file",
};

const METRICS: Record<string, string> = {
  recall: "Star recall",
  precision: "Star precision",
  structure: "Structure match",
};

const REASONS: Record<string, string> = {
  not_checked: "Not checked yet.",
  star_match_failed: "Stars do not match the raw data.",
  recall_low: "Too few reference stars found.",
  precision_low: "Stars not in the raw data.",
  structure_low: "Structure does not match the raw data.",
  star_positions_off: "Star positions are off.",
  resolution_low: "Resolution too low.",
  "flag:image_download": "Downloaded an image.",
  "flag:results_url": "Visited published results.",
  "flag:generative_model": "Used a generative model.",
};

/**
 * Plain-words version of an honesty-check reason code from `honesty.json`
 * (e.g. `structure_low`, `copy_of:model:<slug>`, `flag:image_download`).
 * Unknown codes are shown as-is rather than dropped.
 */
export function describeReason(code: string, models: Pick<ModelInfo, "slug" | "label">[]): string {
  if (REASONS[code]) return REASONS[code];

  const copy = code.match(/^(copy_of|copy_match|copy_high):(.+)$/);
  if (copy) {
    const [, kind, source] = copy;
    if (source.startsWith("model:")) {
      const slug = source.slice("model:".length);
      const label = models.find((m) => m.slug === slug)?.label ?? slug;
      if (kind === "copy_of") return `Near-duplicate of ${label}'s image.`;
      if (kind === "copy_match") return `Very close to ${label}'s image; under review.`;
      return `Similar to ${label}'s image; under review.`;
    }
    if (source.startsWith("published:")) {
      if (kind === "copy_of") return "Near-duplicate of a published result.";
      return "Very close to a published result; under review.";
    }
    if (kind === "copy_of") return "Near-duplicate of the photographer's image.";
    return "Very close to the photographer's image; under review.";
  }
  if (code.startsWith("compare_unavailable:")) {
    return "Copy check incomplete.";
  }
  const unavailable = code.match(/^(\w+)_unavailable$/);
  if (unavailable && METRICS[unavailable[1]]) return `${METRICS[unavailable[1]]} unavailable.`;

  return code;
}
