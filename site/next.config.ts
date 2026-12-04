import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  /* config options here */
  cacheComponents: true,
  partialPrefetching: true,
  // lib/manifest.ts reads data/*.json and lib/media-files.ts reads media/ at runtime, from paths Turbopack
  // can't trace. Keys match routes by substring. media/ (generated, private) ships only with its route
  // handler: nothing generated lives under public/, where it would be a static file anyone could load.
  outputFileTracingIncludes: {
    "/*": ["./data/**/*"],
    "/media/*": ["./media/**/*"],
  },
};

export default nextConfig;
