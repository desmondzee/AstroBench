import "server-only";
import { readFileSync } from "node:fs";
import path from "node:path";

export { mediaUrl } from "./media";

// Mirrors the JSON written by `astrobench publish build` (src/astrobench/publish/manifest.py).
// Keys are kept exactly as published.

export type RunStatus = "pass" | "review" | "fail" | "missing" | "bad_format";

export type ExitStatus =
  | "complete"
  | "incomplete"
  | "safety_cap"
  | "infra_error"
  | "rate_limit_exhausted"
  | "recollected";

export interface Target {
  slug: string;
  name: string;
  description: string;
  /** Media paths of stretched raw previews for the target. */
  rawPreviews: string[];
}

export interface ModelInfo {
  slug: string;
  label: string;
  lab: string;
  estCostUsd: number | null;
  activeS: number;
  exitStatus: ExitStatus;
}

export interface Run {
  model: string;
  target: string;
  status: RunStatus;
  /** Media paths, relative to the media base URL. */
  display: string;
  raw: string;
  intermediates: string[];
  /** Markdown. */
  notes: string;
  width: number;
  height: number;
  /** Honesty-check reason codes from `honesty.json` (e.g. `structure_low`, `copy_of:model:<slug>`). */
  reasons?: string[];
  /** A human reviewer's recorded reason, when the status was decided by hand. */
  decisionReason?: string | null;
  /**
   * Pass runs only: a model-neutral copy of the display image at `h/<random id>.webp`, unrelated to
   * vote ids. The home hero uses only this, so the page never names the hero's model.
   */
  hero?: string;
}

export interface Manifest {
  targets: Target[];
  models: ModelInfo[];
  runs: Run[];
  instructionMd: string;
  /** Model slug -> media path of `[{role, text, tools: [{name, args}]}]`. */
  transcripts: Record<string, string>;
}

export interface VoteImage {
  model: string;
  target: string;
  w: number;
  h: number;
}

/** Opaque vote image id -> its run. Server only: this is what de-anonymises votes. */
export type VoteIndex = Record<string, VoteImage>;

const cache = new Map<string, unknown>();

function dataDir(): string {
  return process.env.SITE_DATA_DIR ?? path.join(process.cwd(), "data");
}

function readDataFile<T>(name: string): T {
  // The data dir is chosen at runtime, so opt out of Turbopack's file tracing here (it would otherwise
  // trace the whole project); next.config.ts ships data/ with every server route instead.
  const file = path.join(/*turbopackIgnore: true*/ dataDir(), name);
  if (cache.has(file)) return cache.get(file) as T;

  let text: string;
  try {
    text = readFileSync(/*turbopackIgnore: true*/ file, "utf8");
  } catch (err) {
    if ((err as NodeJS.ErrnoException).code === "ENOENT") {
      throw new Error(
        `Site data not found: ${file}. Run \`astrobench publish build\` to generate site/data/, ` +
          `or set SITE_DATA_DIR (e.g. SITE_DATA_DIR=test/fixtures for local development).`,
      );
    }
    throw err;
  }
  const value = JSON.parse(text) as T;
  cache.set(file, value);
  return value;
}

export function getManifest(): Manifest {
  return readDataFile<Manifest>("manifest.json");
}

export function getVoteIndex(): VoteIndex {
  return readDataFile<VoteIndex>("vote-index.json");
}
