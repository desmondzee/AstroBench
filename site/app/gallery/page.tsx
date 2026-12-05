import type { Metadata } from "next";
import { Suspense } from "react";
import GalleryGrid from "@/components/GalleryGrid";
import Locked from "@/components/Locked";
import { getDb } from "@/lib/db";
import { shortName } from "@/lib/format";
import { galleryTargets } from "@/lib/gallery";
import { getManifest } from "@/lib/manifest";
import { reveal, type Pick } from "@/lib/sessions";
import { getAccess } from "@/lib/unlock";
import styles from "./gallery.module.css";

export const metadata: Metadata = { title: "Gallery" };

export default function GalleryPage() {
  return (
    <div className="container">
      <header className={styles.intro}>
        <h1 className="h1">Gallery</h1>
      </header>
      {/* Reads the unlock cookie, so it renders per request; the shell above stays static. */}
      <Suspense fallback={null}>
        <Gallery />
      </Suspense>
    </div>
  );
}

/** The picks of the session that unlocked the gallery, to mark them; none if it can't be read. */
async function sessionPicks(sessionId: string | null): Promise<Pick[]> {
  if (!sessionId) return [];
  try {
    const result = await reveal(getDb(), sessionId);
    return typeof result === "string" ? [] : result.picks;
  } catch (err) {
    console.error("Gallery: could not read the visitor's picks", err);
    return [];
  }
}

async function Gallery() {
  const access = await getAccess();
  if (!access.unlocked) {
    return <Locked />;
  }
  const targets = galleryTargets(getManifest(), await sessionPicks(access.sessionId));

  return (
    <>
      {targets.map((target) => (
        <section key={target.slug} id={target.slug} className={styles.target} aria-labelledby={`${target.slug}-title`}>
          <h2 id={`${target.slug}-title`} className="h3">
            {shortName(target.name)}
          </h2>
          <GalleryGrid target={target} />
        </section>
      ))}
    </>
  );
}
