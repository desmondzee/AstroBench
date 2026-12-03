/**
 * Pan and zoom state shared by the two images of a matchup.
 *
 * The view is kept in normalised image coordinates (`cx`, `cy` in 0..1 is the image point at the
 * centre of the box), so it means the same thing for both images even when their boxes differ by
 * a few pixels. Each image turns it into its own CSS transform.
 */
export interface View {
  scale: number;
  cx: number;
  cy: number;
}

export const FULL_VIEW: View = { scale: 1, cx: 0.5, cy: 0.5 };

const clamp = (value: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, value));

/** Largest `width`×`height` with the image's aspect ratio that fits inside the box. */
export function fitContain(w: number, h: number, boxW: number, boxH: number): { width: number; height: number } {
  const ratio = Math.min(boxW / w, boxH / h);
  return { width: w * ratio, height: h * ratio };
}

/** Scale in [1, maxScale]; centre kept far enough in that the image always covers its box. */
export function clampView(view: View, maxScale: number): View {
  const scale = clamp(view.scale, 1, maxScale);
  const half = 0.5 / scale;
  return { scale, cx: clamp(view.cx, half, 1 - half), cy: clamp(view.cy, half, 1 - half) };
}

/** Zoom by `factor` about the point (`px`, `py`) of a `W`×`H` box, keeping that image point under it. */
export function zoomAt(view: View, factor: number, px: number, py: number, W: number, H: number, maxScale: number): View {
  const scale = clamp(view.scale * factor, 1, maxScale);
  const u = view.cx + (px - W / 2) / (W * view.scale);
  const v = view.cy + (py - H / 2) / (H * view.scale);
  return clampView({ scale, cx: u - (px - W / 2) / (W * scale), cy: v - (py - H / 2) / (H * scale) }, maxScale);
}

/** Drag the image by (`dx`, `dy`) screen pixels in a `W`×`H` box. */
export function panBy(view: View, dx: number, dy: number, W: number, H: number): View {
  return clampView({ scale: view.scale, cx: view.cx - dx / (W * view.scale), cy: view.cy - dy / (H * view.scale) }, view.scale);
}

export interface Point {
  x: number;
  y: number;
}

/**
 * One step of a two-finger pinch in a `W`×`H` box (points relative to the box): the view pans with
 * the fingers' midpoint and scales by the change in their distance about the new midpoint, so the
 * image point under the fingers stays under them.
 */
export function pinch(view: View, before: [Point, Point], after: [Point, Point], W: number, H: number, maxScale: number): View {
  const span = ([a, b]: [Point, Point]) => Math.hypot(a.x - b.x, a.y - b.y);
  const mid = ([a, b]: [Point, Point]): Point => ({ x: (a.x + b.x) / 2, y: (a.y + b.y) / 2 });
  const d0 = span(before);
  if (d0 === 0) return view;
  const [m0, m1] = [mid(before), mid(after)];
  return zoomAt(panBy(view, m1.x - m0.x, m1.y - m0.y, W, H), span(after) / d0, m1.x, m1.y, W, H, maxScale);
}

/** Transform for an image element of `W`×`H` with `transform-origin: center`. */
export function transformFor(view: View, W: number, H: number): string {
  const tx = (0.5 - view.cx) * W * view.scale;
  const ty = (0.5 - view.cy) * H * view.scale;
  return `translate3d(${tx}px, ${ty}px, 0) scale(${view.scale})`;
}
