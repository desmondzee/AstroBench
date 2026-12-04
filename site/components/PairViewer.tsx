"use client";
/* eslint-disable @next/next/no-img-element -- vote derivatives are pre-sized WebP from the media route; re-encoding them would alter what is judged */

import {
  useEffect,
  useRef,
  useState,
  type CSSProperties,
  type PointerEvent as ReactPointerEvent,
  type ReactNode,
} from "react";
import { fitContain, FULL_VIEW, panBy, pinch, transformFor, zoomAt, type Point, type View } from "@/lib/zoom";
import styles from "./PairViewer.module.css";

export interface PairImage {
  src: string;
  /** A larger file swapped in once `src` would be upscaled (the vote flow's full-resolution `z/` copy). */
  zoomSrc?: string;
  /** Pixel size of `src`. */
  w: number;
  h: number;
  alt?: string;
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
  /** Called once both images have loaded. */
  onReady?: () => void;
}

/** Safari's trackpad pinch event (not in the DOM typings). */
interface SafariGestureEvent extends UIEvent {
  scale: number;
  clientX: number;
  clientY: number;
}

interface Gesture {
  pointers: Map<number, Point>;
  side: Side | null;
  moved: boolean;
  start: { x: number; y: number; t: number };
}

/**
 * Two images with one shared pan/zoom: wheel or pinch (touch, or a Safari trackpad) zooms both, drag
 * pans both, double-click (or a tap on touch screens) toggles 1:1 and swaps in the full-resolution file.
 */
export default function PairViewer({ left, right, captions, onReady }: Props) {
  const images: Record<Side, PairImage> = { left, right };
  const [view, setView] = useState<View>(FULL_VIEW);
  const [box, setBox] = useState<{ width: number; height: number } | null>(null);
  const [loaded, setLoaded] = useState<Record<Side, boolean>>({ left: false, right: false });
  const [failed, setFailed] = useState<Record<Side, boolean>>({ left: false, right: false });
  const [hiResLoaded, setHiResLoaded] = useState<Record<Side, boolean>>({ left: false, right: false });
  const [hiRes, setHiRes] = useState(false);
  const stage = useRef<HTMLDivElement>(null);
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
    if (bothLoaded) onReadyRef.current?.();
  }, [bothLoaded]);

  /** `side`'s image on screen: client position and size of the fitted image, plus its zoom limits. */
  function geometry(side: Side) {
    const rect = panes.current[side]!.getBoundingClientRect();
    const { w, h } = images[side];
    const content = fitContain(w, h, rect.width, rect.height);
    const oneToOne = Math.max(2, w / content.width);
    return {
      left: rect.left + (rect.width - content.width) / 2,
      top: rect.top + (rect.height - content.height) / 2,
      W: content.width,
      H: content.height,
      oneToOne,
      maxScale: Math.max(4, oneToOne * 2),
    };
  }

  /** Zoom both images by `factor` about a client point over `side`. */
  function zoomAtClient(side: Side, factor: number, clientX: number, clientY: number) {
    const g = geometry(side);
    setView((v) => zoomAt(v, factor, clientX - g.left, clientY - g.top, g.W, g.H, g.maxScale));
  }

  /** The pane under (or nearest to) a client point. */
  function sideAt(clientX: number, clientY: number): Side {
    const distance = (side: Side) => {
      const r = panes.current[side]!.getBoundingClientRect();
      return Math.hypot(Math.max(r.left - clientX, 0, clientX - r.right), Math.max(r.top - clientY, 0, clientY - r.bottom));
    };
    return distance("left") <= distance("right") ? "left" : "right";
  }

  function toggleOneToOne(side: Side, clientX: number, clientY: number) {
    const g = geometry(side);
    const [x, y] = [clientX - g.left, clientY - g.top];
    setView((v) => (v.scale > 1.01 ? FULL_VIEW : zoomAt(FULL_VIEW, g.oneToOne, x, y, g.W, g.H, g.maxScale)));
  }

  // Wheel and Safari trackpad pinch need non-passive listeners to stop the page scrolling or zooming.
  useEffect(() => {
    const root = stage.current!;
    let gestureScale = 1;
    const onWheel = (e: WheelEvent) => {
      if (!(e.target instanceof Node) || !SIDES.some((side) => panes.current[side]!.contains(e.target as Node))) return;
      e.preventDefault();
      const delta = e.deltaMode === 1 ? e.deltaY * 16 : e.deltaY;
      // Chrome and Firefox report a trackpad pinch as ctrl+wheel with small deltas.
      zoomAtClient(sideAt(e.clientX, e.clientY), Math.exp(-delta * (e.ctrlKey ? 0.01 : 0.002)), e.clientX, e.clientY);
    };
    const onGestureStart = (e: Event) => {
      e.preventDefault();
      gestureScale = 1;
    };
    const onGestureChange = (e: Event) => {
      e.preventDefault();
      const { scale, clientX, clientY } = e as SafariGestureEvent;
      const factor = scale / gestureScale;
      gestureScale = scale;
      // iOS Safari also sends these for a touch pinch, which the pointer handlers already apply.
      if (gesture.current.pointers.size > 0 || !Number.isFinite(factor) || factor <= 0) return;
      zoomAtClient(sideAt(clientX, clientY), factor, clientX, clientY);
    };
    const onGestureEnd = (e: Event) => e.preventDefault();
    root.addEventListener("wheel", onWheel, { passive: false });
    root.addEventListener("gesturestart", onGestureStart, { passive: false });
    root.addEventListener("gesturechange", onGestureChange, { passive: false });
    root.addEventListener("gestureend", onGestureEnd, { passive: false });
    return () => {
      root.removeEventListener("wheel", onWheel);
      root.removeEventListener("gesturestart", onGestureStart);
      root.removeEventListener("gesturechange", onGestureChange);
      root.removeEventListener("gestureend", onGestureEnd);
    };
    // The handlers only read refs and the (fixed per matchup) image sizes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  function onPointerDown(side: Side, e: ReactPointerEvent<HTMLDivElement>) {
    lastPointerType.current = e.pointerType;
    if (e.pointerType === "mouse" && e.button !== 0) return;
    const g = gesture.current;
    // A primary pointer starts a fresh gesture: nothing else can be down, so drop any state a missed
    // pointerup left behind.
    if (e.isPrimary) {
      g.pointers.clear();
      g.side = null;
    }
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

    const geo = geometry(side);
    if (others.length === 0) {
      // Fingers jitter a few pixels during a tap; only travel past the slop makes it a drag.
      if (Math.hypot(next.x - g.start.x, next.y - g.start.y) > TAP_SLOP_PX) g.moved = true;
      setView((v) => panBy(v, next.x - prev.x, next.y - prev.y, geo.W, geo.H));
      return;
    }
    const local = (p: Point): Point => ({ x: p.x - geo.left, y: p.y - geo.top });
    const other = local(others[0]);
    setView((v) => pinch(v, [local(prev), other], [local(next), other], geo.W, geo.H, geo.maxScale));
  }

  function onPointerEnd(side: Side, e: ReactPointerEvent<HTMLDivElement>) {
    const g = gesture.current;
    if (!g.pointers.delete(e.pointerId)) return;
    const isTap =
      e.type === "pointerup" && e.pointerType !== "mouse" && !g.moved && e.timeStamp - g.start.t < TAP_MS;
    if (g.pointers.size === 0) g.side = null;
    if (isTap) toggleOneToOne(side, e.clientX, e.clientY);
  }

  // Once `src` would be upscaled on this screen, swap in the full-resolution file (and keep it).
  const contentWidth = box ? fitContain(left.w, left.h, box.width, box.height).width : 0;
  const dpr = typeof window === "undefined" ? 1 : window.devicePixelRatio || 1;
  if (!hiRes && view.scale > 1 && view.scale * contentWidth * dpr > left.w) setHiRes(true);

  const ratio = Math.min(left.w / left.h, right.w / right.h);
  const zoomed = view.scale > 1.01;

  return (
    <div ref={stage} className={styles.pair} style={{ "--ratio": ratio } as CSSProperties}>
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
              // A capture lost without a pointerup (e.g. the element moved) must not leave the gesture stuck.
              onLostPointerCapture={(e) => onPointerEnd(side, e)}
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
                  src={image.src}
                  width={image.w}
                  height={image.h}
                  alt={image.alt ?? (side === "left" ? "First image" : "Second image")}
                  draggable={false}
                  onLoad={() => setLoaded((l) => ({ ...l, [side]: true }))}
                  onError={() => setFailed((f) => ({ ...f, [side]: true }))}
                />
                {hiRes && image.zoomSrc && (
                  <img
                    className={styles.hiRes}
                    data-loaded={hiResLoaded[side] || undefined}
                    src={image.zoomSrc}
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
