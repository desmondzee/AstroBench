import { describe, expect, it } from "vitest";
import { clampView, fitContain, FULL_VIEW, panBy, transformFor, zoomAt } from "./zoom";

/** Screen x (relative to the content box) where image point `u` lands, for a W-wide box. */
const screenX = (u: number, view: { scale: number; cx: number }, W: number) =>
  W / 2 + (u - view.cx) * W * view.scale;

describe("zoom math", () => {
  it("fits an image inside a box without cropping", () => {
    expect(fitContain(2560, 1280, 800, 600)).toEqual({ width: 800, height: 400 });
    expect(fitContain(1000, 2000, 800, 600)).toEqual({ width: 300, height: 600 });
  });

  it("keeps the image point under the pointer fixed while zooming", () => {
    const W = 800;
    const H = 400;
    const px = 600;
    const u = FULL_VIEW.cx + (px - W / 2) / (W * FULL_VIEW.scale);
    const zoomed = zoomAt(FULL_VIEW, 2, px, 100, W, H, 8);
    expect(zoomed.scale).toBe(2);
    expect(screenX(u, zoomed, W)).toBeCloseTo(px);
  });

  it("never lets the image edge pull inside the box", () => {
    const zoomed = zoomAt(FULL_VIEW, 2, 800, 400, 800, 400, 8);
    expect(zoomed.cx).toBeLessThanOrEqual(0.75);
    const panned = panBy(zoomed, -10_000, -10_000, 800, 400);
    expect(panned).toEqual({ scale: 2, cx: 0.75, cy: 0.75 });
  });

  it("clamps scale between 1 and the maximum", () => {
    expect(zoomAt(FULL_VIEW, 0.2, 10, 10, 800, 400, 8)).toEqual(FULL_VIEW);
    expect(zoomAt(FULL_VIEW, 100, 400, 200, 800, 400, 8).scale).toBe(8);
    expect(clampView({ scale: 1, cx: 0.9, cy: 0.1 }, 8)).toEqual(FULL_VIEW);
  });

  it("pans in normalised units so boxes of different sizes stay in sync", () => {
    const zoomed = { scale: 4, cx: 0.5, cy: 0.5 };
    // Dragging 100px right in an 800px box moves the view left by 100 / (800 * 4) of the image.
    expect(panBy(zoomed, 100, 0, 800, 400).cx).toBeCloseTo(0.5 - 100 / 3200);
  });

  it("renders the view as a CSS transform", () => {
    expect(transformFor(FULL_VIEW, 800, 400)).toBe("translate3d(0px, 0px, 0) scale(1)");
    expect(transformFor({ scale: 2, cx: 0.25, cy: 0.75 }, 800, 400)).toBe(
      "translate3d(400px, -200px, 0) scale(2)",
    );
  });
});
