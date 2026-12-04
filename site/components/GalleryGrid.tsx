"use client";
/* eslint-disable @next/next/no-img-element -- display derivatives are pre-sized WebP from the media route */

import Link from "next/link";
import { useEffect, useRef, useState } from "react";
import type { GalleryImage, GalleryTarget } from "@/lib/gallery";
import { shortName } from "@/lib/format";
import PairViewer, { type PairImage } from "./PairViewer";
import styles from "./GalleryGrid.module.css";

const toPair = (image: GalleryImage, targetName: string): PairImage => ({
  src: image.src!,
  w: image.width,
  h: image.height,
  alt: `${targetName} by ${image.label}`,
});

/**
 * One target's final images, every model side by side and labelled. Clicking an image opens it next to
 * another model's in the vote's pan/zoom viewer (both move together); either side can be switched.
 */
export default function GalleryGrid({ target }: { target: GalleryTarget }) {
  const viewable = target.images.filter((image) => image.src);
  const name = shortName(target.name);
  /** Indexes into `viewable` of the left and right image being compared. */
  const [pair, setPair] = useState<[number, number] | null>(null);
  const dialog = useRef<HTMLDialogElement>(null);

  useEffect(() => {
    const d = dialog.current;
    if (pair && !d?.open) d?.showModal();
    if (!pair && d?.open) d.close();
  }, [pair]);

  const chooser = (side: 0 | 1) =>
    pair && (
      <label className={styles.chooser}>
        <span className={styles.srOnly}>{side === 0 ? "First image" : "Second image"}</span>
        <select
          className={styles.select}
          value={pair[side]}
          onChange={(e) => {
            const next: [number, number] = [...pair];
            next[side] = Number(e.target.value);
            setPair(next);
          }}
        >
          {viewable.map((image, i) => (
            <option key={image.model} value={i}>
              {image.label}
            </option>
          ))}
        </select>
        <span className="label secondary">{viewable[pair[side]].statusLabel}</span>
      </label>
    );

  return (
    <>
      <ul className={styles.grid}>
        {target.images.map((image) => {
          const index = viewable.indexOf(image);
          const img = image.src && (
            <img
              src={image.src}
              alt={`${name} by ${image.label}`}
              width={image.width}
              height={image.height}
              loading="lazy"
              decoding="async"
            />
          );
          return (
            <li key={image.model} className={styles.item} data-picked={image.picks > 0 || undefined}>
              {!img ? (
                <div className={`${styles.frame} ${styles.none}`}>
                  <span className="label secondary">No image</span>
                </div>
              ) : viewable.length > 1 ? (
                <button
                  type="button"
                  className={styles.frame}
                  aria-label={`Compare ${image.label}’s image up close`}
                  onClick={() => setPair([index, (index + 1) % viewable.length])}
                >
                  {img}
                </button>
              ) : (
                <Link href={image.href} className={styles.frame}>
                  {img}
                </Link>
              )}
              <div className={styles.meta}>
                <Link href={image.href} className={`${styles.name} body-sm`}>
                  {image.label}
                </Link>
                {image.picks > 0 && (
                  <span className={`${styles.badge} label`}>
                    Your pick{image.picks > 1 ? ` ×${image.picks}` : ""}
                  </span>
                )}
              </div>
              <span className="label secondary">
                {image.lab} · {image.statusLabel}
              </span>
            </li>
          );
        })}
      </ul>

      <dialog
        ref={dialog}
        className={styles.dialog}
        aria-label={`${name}, two images compared`}
        onClose={() => setPair(null)}
      >
        {pair && (
          <>
            <header className={styles.bar}>
              <p className="body">{name}</p>
              <button type="button" className="button button-quiet" onClick={() => setPair(null)}>
                Close
              </button>
            </header>
            <PairViewer
              key={pair.join("/")}
              left={toPair(viewable[pair[0]], name)}
              right={toPair(viewable[pair[1]], name)}
              captions={{ left: chooser(0), right: chooser(1) }}
            />
            <p className={`${styles.hint} label`}>
              <span className={styles.hintPointer}>Scroll to zoom both · drag to pan · double-click for 1:1</span>
              <span className={styles.hintTouch}>Pinch to zoom both · tap for 1:1</span>
            </p>
          </>
        )}
      </dialog>
    </>
  );
}
