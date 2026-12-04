import { STATUS_LABELS } from "./content";
import type { Manifest, RunStatus } from "./manifest";
import { mediaUrl } from "./media";
import type { Pick } from "./sessions";

/** One model's final image of a target, as the gallery shows it (only to unlocked visitors). */
export interface GalleryImage {
  model: string;
  label: string;
  lab: string;
  status: RunStatus;
  statusLabel: string;
  /** The display image's URL; null when the run produced no usable image. */
  src: string | null;
  width: number;
  height: number;
  /** The run's own page. */
  href: string;
  /** How often the visitor picked this image in their session (skips don't count). */
  picks: number;
}

export interface GalleryTarget {
  slug: string;
  name: string;
  images: GalleryImage[];
}

const ORDER: RunStatus[] = ["pass", "review", "fail", "bad_format", "missing"];

/** Every target with every model's final image, passing images first (then manifest order). */
export function galleryTargets(manifest: Manifest, picks: Pick[]): GalleryTarget[] {
  const models = new Map(manifest.models.map((m) => [m.slug, m]));
  const picked = new Map<string, number>();
  for (const pick of picks) {
    if (pick.choice === "skip") continue;
    const key = `${pick.target}/${pick.chosenModel}`;
    picked.set(key, (picked.get(key) ?? 0) + 1);
  }

  return manifest.targets.map((target) => ({
    slug: target.slug,
    name: target.name,
    images: manifest.runs
      .filter((run) => run.target === target.slug)
      .sort((a, b) => ORDER.indexOf(a.status) - ORDER.indexOf(b.status))
      .map((run) => ({
        model: run.model,
        label: models.get(run.model)?.label ?? run.model,
        lab: models.get(run.model)?.lab ?? "",
        status: run.status,
        statusLabel: STATUS_LABELS[run.status],
        src: run.display ? mediaUrl(run.display) : null,
        width: run.width,
        height: run.height,
        href: `/runs/${run.model}/${run.target}`,
        picks: picked.get(`${target.slug}/${run.model}`) ?? 0,
      })),
  }));
}
