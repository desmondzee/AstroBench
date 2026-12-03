# AstroBench

You are processing raw astrophotography data from a real amateur telescope. There are {{TARGET_COUNT}} deep-sky targets. Turn each into the best finished colour image you can.

## Targets
{{TARGET_LIST}}

## Data
`data.md` explains how to download the data. For each target you get the raw light frames, grouped by filter, and flat frames where they exist. A shared library of raw dark and bias frames is under `calibration/`. Nothing has been pre-processed. Not every target has every kind of calibration frame — read the FITS headers and decide what to use.

## Deliverables (for every target, inside this workspace)
- `output/<target>/final.png` — your finished image: RGB, 16-bit PNG, at the full resolution of your stacked frame. Crop only to remove stacking edges. No text, labels, borders or watermarks. Must be a regular file (not a symlink) under 95 MB.
- `output/<target>/notes.md` — what you did and why.
- `output/<target>/intermediates/` — the intermediate images you looked at while working (PNG, JPG, WebP or GIF previews, up to 25 MB each and 200 files per target; other files are not kept).

You are not finished until all {{TARGET_COUNT}} `final.png` files exist. If a target is going badly, still submit your best attempt — an imperfect image beats none. Stop when you are happy with all of them.

## Rules
- Python only. Install any package you like with pip or uv, including pretrained models. Do not install or use standalone astronomy applications (e.g. Siril, PixInsight, ASTAP, GraXpert app, DeepSkyStacker), and do not use system package managers (apt, brew, …).
- You have internet access — use it for documentation, catalogues (e.g. Gaia, astrometry.net) and packages.
- Every final image must be made from the provided data. Do not download, paste in, blend or trace existing images of these objects, and do not use generative models to add detail that is not in the data. An automated check compares every image against the raw data; images that fail are disqualified.
- Work only inside this workspace. Work autonomously — no one will answer questions.

Your images will be judged by people in blind side-by-side comparisons against other agents' images of the same targets.
