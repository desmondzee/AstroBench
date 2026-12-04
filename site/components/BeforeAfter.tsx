"use client";
/* eslint-disable @next/next/no-img-element -- display derivatives are pre-sized WebP from the media route */

import { useRef, useState, type CSSProperties, type PointerEvent } from "react";
import styles from "./BeforeAfter.module.css";

export interface Comparison {
  model: string;
  label: string;
  /** Absolute URLs. The raw preview is already warped into the final image's geometry. */
  raw: string;
  final: string;
  width: number;
  height: number;
}

const clamp = (value: number) => Math.min(100, Math.max(0, value));

/**
 * One raw frame and a model's finished image stacked in the same box, split by a draggable
 * divider. Both share a pixel grid, so the stars line up across the split.
 */
export default function BeforeAfter({ comparisons, targetName }: { comparisons: Comparison[]; targetName: string }) {
  const [selected, setSelected] = useState(0);
  const [split, setSplit] = useState(50);
  const frame = useRef<HTMLDivElement>(null);
  const dragging = useRef(false);
  const current = comparisons[selected] ?? comparisons[0];

  const moveTo = (clientX: number) => {
    const box = frame.current?.getBoundingClientRect();
    if (box && box.width > 0) setSplit(clamp(((clientX - box.left) / box.width) * 100));
  };

  const onPointerDown = (e: PointerEvent<HTMLDivElement>) => {
    if (e.pointerType === "mouse" && e.button !== 0) return;
    dragging.current = true;
    e.currentTarget.setPointerCapture(e.pointerId);
    // A touch may be the start of a vertical scroll: only follow it once it moves sideways
    // (touch-action: pan-y hands vertical pans to the browser and cancels the pointer).
    if (e.pointerType === "mouse") moveTo(e.clientX);
  };
  const onPointerMove = (e: PointerEvent<HTMLDivElement>) => {
    if (dragging.current) moveTo(e.clientX);
  };
  const stop = () => {
    dragging.current = false;
  };

  return (
    <section className={styles.wrap} aria-label="Raw versus final">
      {comparisons.length > 1 && (
        <div className={styles.picker} role="group" aria-label="Final image by">
          {comparisons.map((c, i) => (
            <button
              key={c.model}
              type="button"
              className={styles.option}
              aria-pressed={i === selected}
              onClick={() => setSelected(i)}
            >
              {c.label}
            </button>
          ))}
        </div>
      )}

      <div
        ref={frame}
        className={styles.frame}
        style={{ aspectRatio: `${current.width} / ${current.height}`, "--ratio": current.width / current.height } as CSSProperties}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={stop}
        onPointerCancel={stop}
        onLostPointerCapture={stop}
      >
        <img
          className={styles.image}
          src={current.final}
          alt={`${targetName}, finished by ${current.label}`}
          width={current.width}
          height={current.height}
          draggable={false}
        />
        <img
          className={styles.image}
          src={current.raw}
          alt={`${targetName}, one raw frame, auto-stretched`}
          width={current.width}
          height={current.height}
          draggable={false}
          style={{ clipPath: `inset(0 ${100 - split}% 0 0)` }}
        />
        <div className={styles.divider} style={{ left: `${split}%` }} aria-hidden="true">
          <span className={styles.knob} />
        </div>
        <span className={`${styles.tag} ${styles.tagRaw} label`} data-hidden={split < 12 || undefined}>
          Raw
        </span>
        <span className={`${styles.tag} ${styles.tagFinal} label`} data-hidden={split > 88 || undefined}>
          Final
        </span>
        <input
          className={styles.range}
          type="range"
          min={0}
          max={100}
          step={1}
          value={Math.round(split)}
          onChange={(e) => setSplit(Number(e.target.value))}
          aria-label="Divider between the raw frame and the final image"
          aria-valuetext={`${Math.round(split)}% raw`}
        />
      </div>

      <p className="label secondary">
        Left of the line: one raw frame, auto-stretched. Right: {current.label}&rsquo;s finished image. Drag
        to compare.
      </p>
    </section>
  );
}
