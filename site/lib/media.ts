/**
 * URL of a media path from the manifest or vote index (e.g. `v/<id>.webp`, `runs/<model>/<target>/final.webp`).
 * Media ships inside the deployment and is served by `app/media/[...path]`, which decides who may load each
 * file, so there is deliberately no external media host: one would serve model-labelled files to anyone.
 */
export function mediaUrl(path: string): string {
  return `/media/${path.replace(/^\/+/, "")}`;
}
