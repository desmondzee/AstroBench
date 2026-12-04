/* eslint-disable @next/next/no-img-element -- covers are pre-sized WebP from the media route */
import type { Metadata } from "next";
import Link from "next/link";
import { cacheLife } from "next/cache";
import { passingRuns, targetCover } from "@/lib/content";
import { shortName } from "@/lib/format";
import { getManifest, mediaUrl } from "@/lib/manifest";
import styles from "./targets.module.css";

export const metadata: Metadata = { title: "Targets" };

/**
 * Each target's cover: a random passing run's model-neutral hero copy (or the raw frame), re-drawn every
 * few hours. Never a display image, and never picked by order or rank, which would name its model.
 */
async function targetCovers(): Promise<Record<string, string | null>> {
  "use cache";
  cacheLife("hours");
  const manifest = getManifest();
  return Object.fromEntries(manifest.targets.map((t) => [t.slug, targetCover(manifest, t)]));
}

export default async function TargetsPage() {
  const manifest = getManifest();
  const covers = await targetCovers();

  return (
    <div className="container">
      <header className={styles.intro}>
        <h1 className="h1">Targets</h1>
        <p className="body secondary measure">
          {manifest.targets.length} deep-sky objects, each shot from a backyard rig. Every agent got the
          same raw frames for each one.
        </p>
      </header>

      <ul className={styles.targets}>
        {manifest.targets.map((target) => {
          const passing = passingRuns(manifest, target.slug);
          const cover = covers[target.slug];
          return (
            <li key={target.slug}>
              <Link href={`/targets/${target.slug}`} className={styles.card}>
                <div className={styles.cover}>
                  {cover && <img src={mediaUrl(cover)} alt="" loading="lazy" decoding="async" />}
                </div>
                <h2 className="h3">{shortName(target.name)}</h2>
                <p className="body-sm secondary">{target.description}</p>
                <p className="label secondary">
                  {passing.length === 1 ? "1 passing image" : `${passing.length} passing images`}
                </p>
              </Link>
            </li>
          );
        })}
      </ul>
    </div>
  );
}
