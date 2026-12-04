/* eslint-disable @next/next/no-img-element -- display derivatives are pre-sized WebP from the media route */
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import BeforeAfter, { type Comparison } from "@/components/BeforeAfter";
import Locked, { LockedPending } from "@/components/Locked";
import Unlockable from "@/components/Unlockable";
import { passingRuns, STATUS_LABELS } from "@/lib/content";
import { shortName } from "@/lib/format";
import { CREDIT_URL } from "@/lib/links";
import { getManifest, mediaUrl } from "@/lib/manifest";
import styles from "../targets.module.css";

export function generateStaticParams() {
  return getManifest().targets.map((t) => ({ slug: t.slug }));
}

export async function generateMetadata({ params }: PageProps<"/targets/[slug]">): Promise<Metadata> {
  const { slug } = await params;
  const target = getManifest().targets.find((t) => t.slug === slug);
  return { title: target ? shortName(target.name) : "Target" };
}

export default async function TargetPage({ params }: PageProps<"/targets/[slug]">) {
  const { slug } = await params;
  const manifest = getManifest();
  const target = manifest.targets.find((t) => t.slug === slug);
  if (!target) notFound();

  const models = new Map(manifest.models.map((m) => [m.slug, m]));
  const passing = passingRuns(manifest, slug);
  const others = manifest.runs.filter((r) => r.target === slug && r.status !== "pass");
  const comparisons: Comparison[] = passing
    .filter((r) => r.raw && r.display)
    .map((r) => ({
      model: r.model,
      label: models.get(r.model)?.label ?? r.model,
      raw: mediaUrl(r.raw),
      final: mediaUrl(r.display),
      width: r.width,
      height: r.height,
    }));

  return (
    <div className="container">
      <header className={styles.intro}>
        <Link href="/targets" className={`${styles.crumb} label`}>
          Targets
        </Link>
        <h1 className="h1">{target.name}</h1>
        <p className="body secondary measure">{target.description}</p>
      </header>

      {passing.length > 0 ? (
        <Suspense fallback={<LockedPending />}>
          <Unlockable
            locked={
              <Locked backdrop={target.rawPreviews[0] && mediaUrl(target.rawPreviews[0])}>
                {passing.length === 1 ? "One agent’s image" : `${passing.length} agents’ images`} of this target
                passed the honesty check.
              </Locked>
            }
          >
            {comparisons.length > 0 && <BeforeAfter comparisons={comparisons} targetName={shortName(target.name)} />}
            <section className={styles.section} aria-labelledby="passing-title">
              <h2 id="passing-title" className="h3">
                Every passing image
              </h2>
              <ul className={styles.grid}>
                {passing.map((run) => {
                  const model = models.get(run.model);
                  return (
                    <li key={run.model}>
                      <Link href={`/runs/${run.model}/${run.target}`} className={styles.tile}>
                        <img
                          src={mediaUrl(run.display)}
                          alt={`${shortName(target.name)} by ${model?.label ?? run.model}`}
                          width={run.width}
                          height={run.height}
                          loading="lazy"
                          decoding="async"
                        />
                        <span className={`${styles.tileName} body-sm`}>{model?.label ?? run.model}</span>
                        <span className="label secondary">{model?.lab}</span>
                      </Link>
                    </li>
                  );
                })}
              </ul>
              <Link href={`/gallery#${target.slug}`} className={`${styles.more} body-sm`}>
                Compare every agent side by side in the gallery
              </Link>
            </section>
          </Unlockable>
        </Suspense>
      ) : (
        <p className={`${styles.empty} h3`}>No image of this target has passed the honesty check yet.</p>
      )}

      {others.length > 0 && (
        <section className={styles.section} aria-labelledby="others-title">
          <h2 id="others-title" className="h3">
            Not in voting
          </h2>
          <ul className={styles.others}>
            {others.map((run) => (
              <li key={run.model}>
                <Link href={`/runs/${run.model}/${run.target}`} className={`${styles.other} body-sm`}>
                  <span>{models.get(run.model)?.label ?? run.model}</span>
                  <span className="secondary">{STATUS_LABELS[run.status]}</span>
                </Link>
              </li>
            ))}
          </ul>
        </section>
      )}

      <p className={`${styles.credit} label`}>
        Data: Liu Hao — <a href={CREDIT_URL}>{CREDIT_URL}</a>
      </p>
    </div>
  );
}
