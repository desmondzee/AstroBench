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
  pass: "Passed the honesty check",
  review: "In review",
  fail: "Failed the honesty check",
  missing: "Did not finish: no image",
  bad_format: "Did not finish: unusable image file",
};

const METRICS: Record<string, string> = {
  recall: "Star recall",
  precision: "Star precision",
  structure: "Structure match",
};

const REASONS: Record<string, string> = {
  not_checked: "The honesty check has not been run on this image yet.",
  star_match_failed: "Its stars could not be matched to the stars in the raw data.",
  recall_low: "Too few of the reference stars appear in the right places.",
  precision_low: "It shows too many stars that are not in the raw data.",
  structure_low: "Its large-scale structure does not match the raw data.",
  star_positions_off: "Its stars sit too far from where the raw data puts them.",
  resolution_low: "It has far fewer pixels than the raw data, so fine detail is missing.",
  "flag:image_download": "The transcript shows the agent downloaded an image file.",
  "flag:results_url": "The transcript shows the agent visiting published results.",
  "flag:generative_model": "The transcript mentions a generative or super-resolution model.",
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
      if (kind === "copy_of") return `Near-duplicate of ${label}'s image of this target.`;
      if (kind === "copy_match") return `Very close to ${label}'s image of this target; a human is reviewing it.`;
      return `Quite similar to ${label}'s image of this target; a human is reviewing it.`;
    }
    if (source.startsWith("published:")) {
      if (kind === "copy_of") return "Near-duplicate of a previously published result.";
      return "Very close to a previously published result; a human is reviewing it.";
    }
    if (kind === "copy_of") return "Near-duplicate of the photographer's own processed image.";
    return "Very close to the photographer's own processed image; a human is reviewing it.";
  }
  if (code.startsWith("compare_unavailable:")) {
    return "A comparison image could not be read, so the copy check is incomplete.";
  }
  const unavailable = code.match(/^(\w+)_unavailable$/);
  if (unavailable && METRICS[unavailable[1]]) return `${METRICS[unavailable[1]]} could not be measured.`;

  return code;
}
