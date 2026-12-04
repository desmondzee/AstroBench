/* eslint-disable @next/next/no-img-element -- covers are pre-sized WebP from the media route */
import type { Metadata } from "next";
import Link from "next/link";
import { passingRuns } from "@/lib/content";
import { shortName } from "@/lib/format";
import { getManifest, mediaUrl } from "@/lib/manifest";
import styles from "./targets.module.css";

export const metadata: Metadata = { title: "Targets" };

export default function TargetsPage() {
  const manifest = getManifest();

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
          // Model-neutral only: a passing run's hero copy, or the raw frame. Never a display image.
          const cover = passing.find((r) => r.hero)?.hero ?? target.rawPreviews[0];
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
