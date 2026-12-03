"use client";
/* eslint-disable @next/next/no-img-element -- vote derivatives are pre-sized WebP on the media host; re-encoding them would alter what is judged */

import {
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
} from "react";
import { mediaUrl } from "@/lib/media";
import { fitContain, FULL_VIEW, panBy, transformFor, zoomAt, type View } from "@/lib/zoom";
import styles from "./PairViewer.module.css";

export interface PairImage {
  id: string;
  w: number;
  h: number;
}

type Side = "left" | "right";
const SIDES: readonly Side[] = ["left", "right"];

/** A pointer movement shorter than this still counts as a tap. */
const TAP_SLOP_PX = 6;
const TAP_MS = 300;

interface Props {
  left: PairImage;
  right: PairImage;
  /** Shown under each image (the pick buttons). */
  captions: Record<Side, ReactNode>;
  /** Called once both vote images have loaded. */
  onReady: () => void;
}

interface Gesture {
  pointers: Map<number, { x: number; y: number }>;
  side: Side | null;
  moved: boolean;
  start: { x: number; y: number; t: number };
}

/**
 * Two images with one shared pan/zoom: wheel or pinch zooms both, drag pans both, double-click (or a
 * tap on touch screens) toggles 1:1 and swaps in the full-resolution file.
 */
export default function PairViewer({ left, right, captions, onReady }: Props) {
  const images: Record<Side, PairImage> = { left, right };
  const [view, setView] = useState<View>(FULL_VIEW);
  const [box, setBox] = useState<{ width: number; height: number } | null>(null);
  const [loaded, setLoaded] = useState<Record<Side, boolean>>({ left: false, right: false });
  const [failed, setFailed] = useState<Record<Side, boolean>>({ left: false, right: false });
  const [hiResLoaded, setHiResLoaded] = useState<Record<Side, boolean>>({ left: false, right: false });
  const [hiRes, setHiRes] = useState(false);
  const panes = useRef<Record<Side, HTMLDivElement | null>>({ left: null, right: null });
  // Touch double-taps also fire dblclick; touch toggles on a single tap, so only mice may double-click.
  const lastPointerType = useRef("mouse");
  const gesture = useRef<Gesture>({
    pointers: new Map(),
    side: null,
    moved: false,
    start: { x: 0, y: 0, t: 0 },
  });

  // Both panes share one size (same grid track, same aspect ratio); measure the left one.
  useEffect(() => {
    const pane = panes.current.left;
    if (!pane) return;
    const observer = new ResizeObserver(([entry]) => {
      const { width, height } = entry.contentRect;
      setBox({ width, height });
    });
    observer.observe(pane);
    return () => observer.disconnect();
  }, []);

  const bothLoaded = loaded.left && loaded.right;
  const onReadyRef = useRef(onReady);
  useEffect(() => {
    onReadyRef.current = onReady;
  });
  useEffect(() => {
    if (bothLoaded) onReadyRef.current();
  }, [bothLoaded]);

  /** Where a client point falls inside `side`'s image, plus that image's on-screen size and zoom limits. */
  function locate(side: Side, clientX: number, clientY: number) {
    const rect = panes.current[side]!.getBoundingClientRect();
    const { w, h } = images[side];
    const content = fitContain(w, h, rect.width, rect.height);
    const oneToOne = Math.max(2, w / content.width);
    return {
      x: clientX - rect.left - (rect.width - content.width) / 2,
      y: clientY - rect.top - (rect.height - content.height) / 2,
      W: content.width,
      H: content.height,
      oneToOne,
      maxScale: Math.max(4, oneToOne * 2),
    };
  }

  function toggleOneToOne(side: Side, clientX: number, clientY: number) {
    const at = locate(side, clientX, clientY);
    setView((v) => (v.scale > 1.01 ? FULL_VIEW : zoomAt(FULL_VIEW, at.oneToOne, at.x, at.y, at.W, at.H, at.maxScale)));
  }

  // Wheel zoom needs a non-passive listener to stop the page scrolling.
  useEffect(() => {
    const cleanups = SIDES.map((side) => {
      const pane = panes.current[side]!;
      const onWheel = (e: WheelEvent) => {
        e.preventDefault();
        const delta = e.deltaMode === 1 ? e.deltaY * 16 : e.deltaY;
        const at = locate(side, e.clientX, e.clientY);
        setView((v) => zoomAt(v, Math.exp(-delta * 0.002), at.x, at.y, at.W, at.H, at.maxScale));
      };
      pane.addEventListener("wheel", onWheel, { passive: false });
      return () => pane.removeEventListener("wheel", onWheel);
    });
    return () => cleanups.forEach((cleanup) => cleanup());
    // `locate` only reads refs and the (fixed per matchup) image sizes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function onPointerDown(side: Side, e: ReactPointerEvent<HTMLDivElement>) {
    lastPointerType.current = e.pointerType;
    if (e.pointerType === "mouse" && e.button !== 0) return;
    const g = gesture.current;
    if (g.side && g.side !== side) return; // one gesture at a time, in one pane
    e.currentTarget.setPointerCapture(e.pointerId);
    if (g.pointers.size === 0) {
      g.side = side;
      g.moved = false;
      g.start = { x: e.clientX, y: e.clientY, t: e.timeStamp };
    } else {
      g.moved = true; // a second finger makes it a pinch, not a tap
    }
    g.pointers.set(e.pointerId, { x: e.clientX, y: e.clientY });
  }

  function onPointerMove(side: Side, e: ReactPointerEvent<HTMLDivElement>) {
    const g = gesture.current;
    const prev = g.pointers.get(e.pointerId);
    if (!prev || g.side !== side) return;
    const next = { x: e.clientX, y: e.clientY };
    const others = [...g.pointers].filter(([id]) => id !== e.pointerId).map(([, p]) => p);
    g.pointers.set(e.pointerId, next);

    if (others.length === 0) {
      const dx = next.x - prev.x;
      const dy = next.y - prev.y;
      // Fingers jitter a few pixels during a tap; only travel past the slop makes it a drag.
      if (Math.hypot(next.x - g.start.x, next.y - g.start.y) > TAP_SLOP_PX) g.moved = true;
      const at = locate(side, next.x, next.y);
      setView((v) => panBy(v, dx, dy, at.W, at.H));
      return;
    }

    // Pinch: zoom by the change in finger distance about the new midpoint, pan by the midpoint's travel.
    const other = others[0];
    const before = { x: (prev.x + other.x) / 2, y: (prev.y + other.y) / 2, d: Math.hypot(prev.x - other.x, prev.y - other.y) };
    const after = { x: (next.x + other.x) / 2, y: (next.y + other.y) / 2, d: Math.hypot(next.x - other.x, next.y - other.y) };
    if (before.d === 0) return;
    const at = locate(side, after.x, after.y);
    setView((v) =>
      zoomAt(panBy(v, after.x - before.x, after.y - before.y, at.W, at.H), after.d / before.d, at.x, at.y, at.W, at.H, at.maxScale),
    );
  }

  function onPointerEnd(side: Side, e: ReactPointerEvent<HTMLDivElement>) {
    const g = gesture.current;
    if (!g.pointers.delete(e.pointerId)) return;
    const isTap =
      e.type === "pointerup" && e.pointerType !== "mouse" && !g.moved && e.timeStamp - g.start.t < TAP_MS;
    if (g.pointers.size === 0) g.side = null;
    if (isTap) toggleOneToOne(side, e.clientX, e.clientY);
  }

  // Once the vote file would be upscaled on this screen, swap in the full-resolution one (and keep it).
  const contentWidth = box ? fitContain(left.w, left.h, box.width, box.height).width : 0;
  const dpr = typeof window === "undefined" ? 1 : window.devicePixelRatio || 1;
  if (!hiRes && view.scale > 1 && view.scale * contentWidth * dpr > left.w) setHiRes(true);

  const ratio = Math.min(left.w / left.h, right.w / right.h);
  const zoomed = view.scale > 1.01;

  return (
    <div className={styles.pair} style={{ "--ratio": ratio } as CSSProperties}>
      {SIDES.map((side) => {
        const image = images[side];
        const content = box ? fitContain(image.w, image.h, box.width, box.height) : null;
        return (
          <figure key={side} className={styles.cell}>
            <div
              ref={(el) => {
                panes.current[side] = el;
              }}
              className={styles.pane}
              data-zoomed={zoomed || undefined}
              onPointerDown={(e) => onPointerDown(side, e)}
              onPointerMove={(e) => onPointerMove(side, e)}
              onPointerUp={(e) => onPointerEnd(side, e)}
              onPointerCancel={(e) => onPointerEnd(side, e)}
              onDoubleClick={(e) => lastPointerType.current === "mouse" && toggleOneToOne(side, e.clientX, e.clientY)}
            >
              <div
                className={styles.frame}
                data-loaded={loaded[side] || undefined}
                style={
                  content
                    ? { width: content.width, height: content.height, transform: transformFor(view, content.width, content.height) }
                    : undefined
                }
              >
                <img
                  ref={(img) => {
                    // A preloaded image can finish before React sees its load event.
                    if (img?.complete && img.naturalWidth > 0 && !loaded[side]) {
                      setLoaded((l) => ({ ...l, [side]: true }));
                    }
                  }}
                  src={mediaUrl(`v/${image.id}.webp`)}
                  width={image.w}
                  height={image.h}
                  alt={`${side === "left" ? "Left" : "Right"} image`}
                  draggable={false}
                  onLoad={() => setLoaded((l) => ({ ...l, [side]: true }))}
                  onError={() => setFailed((f) => ({ ...f, [side]: true }))}
                />
                {hiRes && (
                  <img
                    className={styles.hiRes}
                    data-loaded={hiResLoaded[side] || undefined}
                    src={mediaUrl(`z/${image.id}.webp`)}
                    alt=""
                    draggable={false}
                    onLoad={() => setHiResLoaded((l) => ({ ...l, [side]: true }))}
                  />
                )}
              </div>
              {failed[side] && <p className={`${styles.failed} label secondary`}>This image didn’t load.</p>}
            </div>
            <figcaption className={styles.caption}>{captions[side]}</figcaption>
          </figure>
        );
      })}
    </div>
  );
}
