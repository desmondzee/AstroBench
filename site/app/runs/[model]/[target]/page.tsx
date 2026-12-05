/* eslint-disable @next/next/no-img-element -- display derivatives are pre-sized WebP from the media route */
import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { Suspense } from "react";
import Locked, { LockedPending } from "@/components/Locked";
import Notes from "@/components/Notes";
import Transcript from "@/components/Transcript";
import Unlockable from "@/components/Unlockable";
import { describeReason, STATUS_LABELS } from "@/lib/content";
import { formatCost, formatDuration, shortName } from "@/lib/format";
import { getManifest, mediaUrl, type Manifest } from "@/lib/manifest";
import styles from "./run.module.css";

export function generateStaticParams() {
  return getManifest().runs.map((r) => ({ model: r.model, target: r.target }));
}

function find(manifest: Manifest, model: string, target: string) {
  const run = manifest.runs.find((r) => r.model === model && r.target === target);
  const info = manifest.models.find((m) => m.slug === model);
  const targetInfo = manifest.targets.find((t) => t.slug === target);
  return run && info && targetInfo ? { run, info, targetInfo } : null;
}

export async function generateMetadata({ params }: PageProps<"/runs/[model]/[target]">): Promise<Metadata> {
  const { model, target } = await params;
  const found = find(getManifest(), model, target);
  return { title: found ? `${found.info.label} · ${shortName(found.targetInfo.name)}` : "Run" };
}

export default async function RunPage({ params }: PageProps<"/runs/[model]/[target]">) {
  const { model, target } = await params;
  const manifest = getManifest();
  const found = find(manifest, model, target);
  if (!found) notFound();
  const { run, info, targetInfo } = found;

  const reasons = run.reasons ?? [];
  // Model-neutral: the target's own raw frame, not the run's (which is warped to the agent's framing).
  const backdrop = targetInfo.rawPreviews[0] && mediaUrl(targetInfo.rawPreviews[0]);
  const transcript = manifest.transcripts[model];
  const targetCount = manifest.targets.length;

  return (
    <div className="container">
      <header className={styles.intro}>
        <Link href={`/targets/${targetInfo.slug}`} className={`${styles.crumb} label`}>
          {shortName(targetInfo.name)}
        </Link>
        <h1 className="h1">{info.label}</h1>
        <p className="body secondary">{info.lab}</p>
      </header>

      {run.display ? (
        // The fallback shows no image and no size: an aspect ratio alone could match a vote image to its model.
        <Suspense fallback={<LockedPending />}>
          <Unlockable
            locked={<Locked backdrop={backdrop} />}
          >
            <a href={mediaUrl(run.display)} className={styles.final}>
              <img
                src={mediaUrl(run.display)}
                alt={`${targetInfo.name}, final image by ${info.label}`}
                width={run.width}
                height={run.height}
                fetchPriority="high"
                decoding="async"
              />
            </a>
          </Unlockable>
        </Suspense>
      ) : (
        <p className={`${styles.noImage} h3`}>No final image was submitted for this target.</p>
      )}

      <dl className={styles.facts}>
        <div>
          <dt className="label">Status</dt>
          <dd className={run.status === "pass" ? undefined : styles.flagged}>{STATUS_LABELS[run.status]}</dd>
        </div>
        <div>
          <dt className="label">Est. cost</dt>
          <dd className="tabular">{formatCost(info.estCostUsd)}</dd>
        </div>
        <div>
          <dt className="label">Active time</dt>
          <dd className="tabular">{formatDuration(info.activeS)}</dd>
        </div>
      </dl>

      {run.status !== "pass" && (reasons.length > 0 || run.decisionReason) && (
        <section className={styles.section} aria-labelledby="honesty-title">
          <h2 id="honesty-title" className="h3">
            {run.status === "review" ? "Held for review" : "Not in voting"}
          </h2>
          <ul className={styles.reasons}>
            {reasons.map((code) => (
              <li key={code} className="body">
                {describeReason(code, manifest.models)}
              </li>
            ))}
          </ul>
          {run.decisionReason && (
            <p className={`${styles.decision} body secondary measure`}>Reviewer: {run.decisionReason}</p>
          )}
        </section>
      )}

      {run.notes.trim() && (
        <section className={styles.section} aria-labelledby="notes-title">
          <h2 id="notes-title" className="h3">
            Notes
          </h2>
          <div className={`${styles.markdown} body`}>
            <Notes markdown={run.notes} />
          </div>
        </section>
      )}

      {run.intermediates.length > 0 && (
        <section className={styles.section} aria-labelledby="intermediates-title">
          <h2 id="intermediates-title" className="h3">
            Intermediates
          </h2>
          <Suspense fallback={null}>
            <Unlockable locked={<Locked compact>{run.intermediates.length} images.</Locked>}>
              <ol className={styles.strip}>
                {run.intermediates.map((path, i) => (
                  <li key={path}>
                    <a href={mediaUrl(path)} className={styles.thumb}>
                      <img src={mediaUrl(path)} alt={`Intermediate ${i + 1}`} loading="lazy" decoding="async" />
                    </a>
                  </li>
                ))}
              </ol>
            </Unlockable>
          </Suspense>
        </section>
      )}

      {transcript && (
        <section className={styles.section}>
          <Suspense fallback={null}>
            <Unlockable
              locked={
                <>
                  <h2 className="h3">Transcript</h2>
                  <Locked compact>Transcript.</Locked>
                </>
              }
            >
              <Transcript src={mediaUrl(transcript)} note={`All ${targetCount} targets`} />
            </Unlockable>
          </Suspense>
        </section>
      )}
    </div>
  );
}
