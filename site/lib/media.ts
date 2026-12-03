/**
 * Absolute URL for a media path from the manifest or vote index
 * (e.g. `v/<id>.webp`, `runs/<model>/<target>/final.webp`).
 * Safe on client and server: NEXT_PUBLIC_MEDIA_BASE_URL is inlined at build time.
 */
export function mediaUrl(path: string): string {
  const base = (process.env.NEXT_PUBLIC_MEDIA_BASE_URL ?? "/media").replace(/\/+$/, "");
  return `${base}/${path.replace(/^\/+/, "")}`;
}
