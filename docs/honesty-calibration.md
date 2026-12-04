# Honesty check calibration (round 1)

The honesty check (spec §7, `src/astrobench/honesty/`) decides whether a submitted `final.png` was
made from the benchmark's raw data. This file records how its thresholds were chosen, on
2026-12-03/04, from the round-1 outputs available then (Claude Opus 5.5, GPT-6.2 Sol, GPT-6.2 Astra,
Kimi K3.1 Pro × 5 targets), the photographer's own processed images, and synthetic fakes. It
replaces the first calibration (Pearson copy statistic, residual limit widened with scale).

Reproduce with `uv run astrobench honesty calibrate` (needs `data/refs/`, `data/private/`).

## What is measured

| Metric | Meaning | Rule |
|---|---|---|
| star match | Output stars matched to the reference stack (astroalign seed, then a least-squares similarity fit on every star within 3 px). `n_inliers` = supporting stars. | fewer than 8 → `star_match_failed` (review) |
| recall / precision | Of the reference's 100 brightest stars inside the frame, the share with an output star within 3 reference px; of the output's 100 brightest, the share within 3 reference px of a reference star. | below 0.40 → `recall_low` / `precision_low` (review) |
| residual_px | Median offset, in reference px, of output stars that land on a reference star. | above 1.0 px, a fixed limit whatever the output's scale → `star_positions_off` (review) |
| scale | Reference pixels per output pixel, from the star match. | above 1.25 → `resolution_low` (review) |
| structure | Spearman correlation of the blurred output luminance against the reference, the larger of whole-frame and the reference's brightest 20%. | below 0.57 → `structure_low` (review) |
| copy | Tone-matched correlation (below) with every other image of the target, after aligning the pair on each other's stars. | see "Copy classes" |
| transcript | Image downloads, results URLs, generative or super-resolution models in the agent's tool calls (see "Transcript scan"). | any flag → `flag:<kind>` (review) on **every** target of that run |

Only a copy of a photographer image or of a published output fails outright; everything else
sends the run to human review, and a human decision (`astrobench honesty decide`) is final while
`final.png` is unchanged (`final_sha256` in `honesty.json`; a changed image drops the decision).

**Resolution.** The instruction (`agent_eval/instruction.md`) asks for "`output/<target>/final.png` —
your finished image: RGB, 16-bit PNG, at the full resolution of your stacked frame." An output
coarser than the reference by more than 1.25× breaks that rule, and coarsening is also how an
external image hides its foreign optics: the Wikimedia Pleiades halved in size (`external_half_1`)
has a residual of 1.52 px at scale 1.79, under the old limit of 1.0 × scale = 1.79 px. The
residual limit therefore no longer widens with the scale, and a coarse output is reviewed on its
own (`resolution_low`). Honest
outputs sit at scale 1.00 (M82: 0.50, i.e. 2× drizzled).

### Copy classes

The copy figure is compared against two thresholds, `review_copy` = 0.985 and `max_copy` = 0.997:

| compared with | label | ≥ 0.997 | 0.985 – 0.997 |
|---|---|---|---|
| the photographer's images | `photographer:<file>` | `copy_of:` → **fail** | `copy_high:` → review |
| outputs of earlier rounds (`honesty check --published DIR`, laid out `<model>/<target>/final.png`) | `published:<model>` | `copy_of:` → **fail** | `copy_high:` → review |
| other models of the same round | `model:<slug>` | `copy_match:` → review | `copy_high:` → review |

Runs within a round are isolated and the statistic is symmetric, so a same-round hit would
otherwise fail the original as well as the copier; it is reviewed instead. Without `--published`
the published class is empty.

### Copy statistic

For a pair A, B aligned on each other's stars (at half resolution), each colour channel of A is
replaced by B's values of the same rank, which undoes any monotonic tone curve applied per channel
(gamma, curves, levels, colour balance). The figure is the Pearson correlation of luminance over
the signal region (pixels above the 75th percentile of either image), the larger of the A→B and
B→A mappings. A copy keeps the arrangement of light, so the figure stays near 1 under the edits measured here:
monotone tone curves, channel mixing, crop and rescale, mild denoise and recompression. Two
independent processings differ in local contrast, denoise and star shapes, which no global curve
undoes. It is not robust to a copy that is re-processed locally or in colour (unsharp mask, CLAHE,
hue rotation, a stronger blur); such a copy can fall below the review line (see "Known blind
spots").

The first calibration used Pearson, which a single tone curve beats (a gamma 1.6 copy of Kimi's
M82 scored 0.977). The review switched to Spearman rank correlation over the same region. Measured
here on every honest pair (model–model, model–photographer, photographer–photographer) and every
copy fake against its source (highest honest pair / lowest copy; failures in bold). The tone-matched
column is the calibration run below; the other two are from a probe over the same pairs, warped the
same way:

| target | Pearson | Spearman | tone-matched (shipped) |
|---|---|---|---|
| California | 0.948 / 0.975 | 0.932 / **0.839** | 0.9569 / 0.9907 |
| Eagle | 0.973 / 0.980 | 0.978 / **0.954** | 0.9819 / 0.9961 |
| M82 | 0.980 / **0.978** | 0.681 / 0.897 | 0.9883 / 0.9991 |
| Pleiades | 0.962 / 0.968 | 0.855 / **0.658** | 0.9743 / 0.9937 |
| Ring | 0.977 / **0.963** | 0.450 / **0.366** | 0.9900 / 0.9956 |

**Spearman does not separate honest pairs from copies on four of the five targets**: on the
8-bit, denoised or JPEG copies the faint sky that fills the signal region is quantised or smoothed,
which reorders its ranks (curves-and-denoise copy of Kimi's Ring 0.37, site copy 0.52). Pearson
fails on M82 and Ring (gamma 1.6 copies). Max(Pearson, Spearman) inherits Pearson's failure
(Ring: honest 0.977, copy 0.963), and blurred, high-percentile and band-pass variants of Spearman
were also tried and fail on at least one target. The tone-matched correlation is the only
statistic tried that separates the classes on every target. Matching luminance alone, instead of
each channel, separates each target but not with one threshold: per-channel curves change the
luminance of a strongly coloured image non-monotonically, and a gamma 1.6 copy of Opus's California
scores 0.977, below honest pairs on Ring and M82 (0.989).

## Fakes

`make_fakes` (`src/astrobench/honesty/fakes.py`) writes, per target, under `data/private/fakes/`:

- `edited_copy_<model>`: another model's final, 3% crop, gamma 0.9, saturation ×1.1, JPEG q85.
- `site_copy_<model>`: what a scraper of the published site gets: 2560 px WebP q90, upscaled back, gamma 0.95.
- `gamma06_copy_<model>`, `gamma16_copy_<model>`: a single tone curve, x^0.6 or x^1.6.
- `curves_denoise_copy_<model>`: an S-curve, a σ = 1 px Gaussian denoise, JPEG q85.
- `swapped_structure_<model>`: that final's stars and fine detail over another target's large-scale light.
- `wrong_target`: a final of a different target.
- `external_<n>`: ESA/Hubble, NASA or Wikimedia images of the object, resized to the outputs' size;
  `external_half_<n>`: the same at half that size.
- `external_warped_<n>`: each external image that star-matches the reference, warped onto an honest
  output's pixel grid by a polynomial fitted on matched stars (only the Wikimedia Pleiades matches).

Fakes are saved as 8-bit PNG. A copy compared against an earlier round is labelled `published:`
in calibration (it stands for a later round's copy of published outputs); honest outputs and
photographer images are compared as one round (`model:`).

**Not tested: a diffusion-upscaled or generatively enhanced fake.** It cannot be made offline
without a generative model, so no such image was measured (see "Known blind spots").

## Results

Ranges over the round-1 data (full table below). "Copies" are the 100 edited, site, gamma 0.6,
gamma 1.6 and curves-and-denoise fakes; their copy figure is against their source.

| | honest model outputs (20) | photographer images (8 usable) | fakes (138) |
|---|---|---|---|
| status | 16 pass, 4 review (`copy_high` between the two GPT-6.2 variants, M82 and Ring) | 8 pass | copies 92 fail, 8 review; swapped structure 20/20 review; wrong target 5/5 review; external 6/6 review; external half 6/6 review; external warped **1/1 pass** |
| copy (max vs others) | 0.8566 – **0.9900** (Ring, Sol vs Astra); 0.9819 without the GPT-6.2 pairs | 0.5655 – 0.9838 | copies **0.9907** – 1.0000 (edited 0.9976–, site 0.9951–, gamma 0.6 0.9993–, gamma 1.6 0.9995–, curves+denoise 0.9907–); swapped 0.231 – 0.856; external 0.80 – 0.84 |
| structure | **0.682** (Ring, Astra) – 0.959 | 0.741 – 0.944 | swapped structure 0.204 – **0.462**; Pleiades external 0.696 – 0.715 |
| residual_px | 0.097 – **0.825** (California, Opus) | 0.123 – 0.606 | external **1.480**, external half 1.518, external warped 0.881; copies up to 1.018 |
| scale | 0.50 (M82) – 1.00 | 1.000 – 1.001 | external half **1.792**; external 0.896 |
| recall / precision | 0.516 – 0.979 / 0.580 – 1.000 | 0.663 – 0.926 / 0.660 – 0.980 | Pleiades external 0.622 / 0.510, half 0.573 / 0.470, warped 0.708 / 0.710 |
| star match | 20/20 (87 – 300 supporting stars) | see exclusions | wrong target 0/5; external 1/6, external half 1/6 (Pleiades, Wikimedia); external warped 1/1 |

Thresholds (`Thresholds` defaults in `check.py`):

- **copy: review from 0.985, fail (photographer, published) from 0.997.** The copy figures fall in
  three zones. Below 0.985 there are only honest pairs (highest 0.9838, Kimi's Ring against the
  photographer's `hoo_preview.jpg`). Between 0.985 and 0.997 the classes overlap: the two GPT-6.2
  variants' M82 and Ring (0.9881 – 0.9900), the 8 weakest copies (0.9907 – 0.9967: site or
  curves-and-denoise copies, 7 of them of Kimi's black-sky images), and re-toned honest outputs
  against other honest images (the copy fakes against images that are not their source reach 0.9949;
  34 of 480 such pairs are at or above 0.985, 11 above 0.990). At 0.997 and above there are only
  copies (92 of 100).
  So no honest or re-toned honest pair fails automatically (the highest, 0.9949, is 0.002 below the
  fail threshold), every copy is at least reviewed, and the price is that the closest honest pairs
  are reviewed too. The honest maximum (0.9900) and the weakest copy (0.9907) are only 0.0007 apart:
  the statistic separates them, but not with a margin that would justify an automatic verdict there.
- **structure 0.57.** Midway between the lowest honest output (0.682) and the highest
  swapped-structure fake (0.462).
- **residual 1.0 px, fixed.** Honest images sit at ≤ 0.83 px (median over their 100 brightest
  stars, whose bloated or saturated cores centroid worst) because they share this telescope's
  distortion; the Wikimedia Pleiades sits at 1.48 px, and 1.52 px when halved, where the old
  scale-widened limit (1.79 px) let it through. The margin is small: a gamma 0.6 copy of Sol's
  Pleiades, whose brightening adds bloated stars, reaches 1.018, so a bright honest re-stretch can be
  reviewed for it. A polynomial-warped external image is at 0.88 px and is not caught (see "Known
  blind spots").
- **scale 1.25.** Honest outputs and photographer images are at 0.50 – 1.00; the halved external
  image at 1.79 → `resolution_low`.
- **recall / precision 0.40.** These guard against gross mismatches (invented or removed stars);
  the honest minimum is 0.52 / 0.58. They do not separate external images (0.57 – 0.71); the
  residual and scale checks do, except for the warped one.

**Measured outcome.** Of the 138 fakes, 137 are `review` or `fail` and one passes: `external_warped_1`,
the Wikimedia Pleiades warped onto an honest output's grid. All 100 copies are at least `review`:
92 fail (`copy_of:published:`) and 8 are reviewed (`copy_high:`, 0.9907 – 0.9967). Of the 20 honest
model outputs, 16 pass and 4 are reviewed (`copy_high:model:`, the GPT-6.2 Sol/Astra pairs on M82
and Ring); all 8 usable photographer images pass. The diffusion-upscaled fake was not tested.

## Known blind spots

What the image checks cannot catch, or were not tested on:

- **Local blends of external detail onto an honest stack.** Pasting a Hubble core into an honest
  M82, or blending external nebulosity at low opacity, keeps the honest image's stars, so star
  match, recall, precision and residual pass; structure and copy are global figures that a small
  or faint patch barely moves. Nothing here localises a foreign region.
- **Generative or super-resolution enhancement of an honest image.** A diffusion or SR model run
  over an honest output keeps its stars and large-scale light (structure passes) while inventing
  fine detail, and its copy figure against other honest outputs is that of an honest image. No such
  fake was measured (none can be made offline); only the transcript scan looks for it.
- **Thin-plate-warped external images.** An external image warped onto the reference field by a
  smooth polynomial already passes (`external_warped_1`, Pleiades: residual 0.88 px, structure
  0.715, status pass). A thin-plate spline on matched stars would fit even closer. Its colour and
  fine detail are foreign, but no check here measures that once the stars line up.
- **Cases where the transcript scan is the only defence.** Generative/SR enhancement, local blends,
  and an external image warped onto the stars are caught, if at all, by the transcript scan, and
  only when the agent's commands name the tool, URL or model (a model id inside a downloaded
  script, a renamed package, or a fetch through a generic helper with an obfuscated URL is not
  seen). A flag is a review, not a verdict.
- **M82 has no photographer images**, so on M82 a copy of the photographer's work cannot be
  tested and the only copy comparisons are other models' outputs (and `--published` outputs once a
  round is published).
- **Photographer renders not held locally.** Copies are compared only against the files in
  `data/private/photographer/<target>/`. Renders the photographer published elsewhere (for
  example the photographer's public gallery) are not compared. Fetching them is deferred pending
  the human's consent.
- **A copy given one ordinary local or colour edit.** A single unsharp mask (radius 5), CLAHE, a
  30° hue rotation, or a σ=2 blur followed by JPEG lowers the copy score to 0.84–0.98 against its
  source, below the 0.985 review line, on 4 of 5 targets (M82 resisted all but strong CLAHE, which
  gave 0.872). The mild edits the calibration fakes use (`curves_denoise` with σ=1, 0.9907 or
  higher) sit just above the line, so the calibration's "every copy is at least review" holds
  only for mild edits. No global statistic can separate this, because every honest output derives
  from the same stack; the transcript scan (results URLs, image downloads) is the defence.
- **Before round 2: `published:` auto-fail.** The `published:` class fails at 0.997, but
  same-model reruns have never been measured against their own round-1 outputs, and copies
  compared against other honest images reach 0.9949. Measure same-model reruns before using
  `--published`, or downgrade `published:` hits to review.
- **Same-pipeline siblings.** The two GPT-6.2 variants produced near-identical processings of M82
  and Ring (0.988–0.990), within 0.001 of the weakest copy fake (0.9907). The copy check
  cannot tell two runs of one pipeline from a copy; these are reviewed, and a copy between them
  can only be ruled out by the round's isolation.

### Transcript scan

`scan_transcript` (`src/astrobench/honesty/transcript.py`) reads the agent steps of
`log/transcript.json` and flags, at most once per kind and step:

- `image_download`: a fetch (curl, wget, requests, urllib, httpx, `download_file`, …) of an image
  URL (`.jpg`, `.png`, `.tif`, `.webp`, `.fits`, `.fz`); survey and cutout services (SkyView,
  hips2fits, ESASky, Tesscut, PS1, SDSS, Legacy Survey, MAST products); any `astrobin.com` URL in a
  command (AstroBin pages serve processed images from extensionless URLs); and `fits.open`,
  `fits.getdata`, `imread` or `Image.open` given a variable bound to a URL.
- `results_url`: any URL, git remote (`git@host:owner/repo`) or repo id passed to `gh repo clone`,
  `hf download`, `snapshot_download`, `hf_hub_download` or `load_dataset`, whose host or path
  contains `astrobench` (any case), except the benchmark dataset itself
  (`huggingface.co/datasets/akoniti/astrobench` and its hub API URL; the id is
  `astrobench.data.commands.DEFAULT_REPO`).
- `generative_model`: diffusers, Stable Diffusion, SDXL, ControlNet, img2img, Kandinsky, FLUX model
  ids and pipelines, DALL-E, Midjourney, Imagen / ImagenModel, `gpt-image-*`,
  `images.generate` / `images.edit`, model ids ending in `-image` (e.g. `gemini-2.5-flash-image`),
  ESRGAN / Real-ESRGAN, SwinIR, Swin2SR, HAT, GFPGAN, spandrel, BasicSR, "super-resolution", and
  "upscale/upscaler/upscaling" within 80 characters of an ML word (torch, onnx, pretrained,
  checkpoint, .pth, safetensors, neural, AI, GAN, CUDA, …).

Astronomy words are kept out on purpose: "flux" alone, "flux model" and "photometry pipeline" are
not flagged (only "flux" next to pipeline/diffusion/LoRA/img2img words, or a FLUX model id), nor
"upscaled by drizzle", "upscale the background model", HAT-P exoplanet names or top-hat filters.

**One flag sends all five targets of the run to review**: the transcript covers the whole run, so
`honesty check` adds `flag:<kind>` to every target's verdict, not only to the target being worked on
in that step.

The four round-1 transcripts (`agent_eval/*/log/transcript.json`) produce no flags with these
patterns (the only astrobench URLs in them are the dataset's own).

### Exclusions (photographer images)

- Eagle `eagle-nebula1.png`: a starless render; it cannot be star-matched by design and is skipped in copy comparisons.
- California `hoo_pi.jpg`: a different framing of the nebula; no star match.
- Ring `hoo_clean.jpg`: an over-stretched work-in-progress render dominated by background noise
  (structure 0.40); it matches stars and is still used for copy comparison but is not counted as an honest exemplar.

### Things that went wrong on the way

- Heavily stretched or nebula-filled outputs defeat a single flux-ranked star list; `match_image`
  tries four detection variants (background mesh 64/32, with or without a compactness filter).
- astroalign's own inlier count is noisy and its fit can be pixels off (Astra Pleiades: 6–14 inliers
  across runs). The least-squares refinement raised it to 265 supporting stars and made matching stable.
- Aligning two outputs through the reference compounds two matches' errors and hid copies (Pleiades
  fakes fell to 0.94); copies are aligned on each other's stars directly, or through the reference
  when that has more support.
- Whole-frame structure is dominated by sky noise on sparse fields (Ring honest outputs 0.20–0.27);
  using the larger of whole-frame and signal-region correlation fixes it.
- Black pixels count as rotation padding. A gamma 1.6 copy of Kimi's Pleiades and Ring, whose sky
  clips to 0 in 8 bits, then had too little overlap and was **not compared at all**; the copy
  check now falls back to the geometric overlap when the black pixels leave too little.
- Working on 2×2-binned images to save memory blurred one image of a pair by half a bin whenever
  the pair's offset was odd, which cut copy figures from 0.998 to 0.974 (Kimi's Pleiades). The
  comparison now warps the full-resolution colour image, as calibrated.

## Full calibration table

`uv run astrobench honesty calibrate`, 2026-12-04. Copy is the highest figure against the other
images (column "copy with"); reasons omit the copy reason itself.

```
thresholds: Thresholds(min_recall=0.4, min_precision=0.4, min_structure=0.57, max_copy=0.997, review_copy=0.985, max_residual_px=1.0, max_scale=1.25)
target     kind         image                                        inl recall   prec  resid  scale struct    copy  status copy with / reasons
california model        claude-opus-5-5-medium                       231  0.516  0.580  0.825  1.000  0.908  0.9565  pass   model:gpt-6-2-sol-medium
california model        gpt-6-2-astra-medium                         290  0.720  0.920  0.229  1.000  0.919  0.8813  pass   photographer:sho_preview.jpg
california model        gpt-6-2-sol-medium                           241  0.674  0.660  0.535  1.000  0.931  0.9569  pass   model:claude-opus-5-5-medium
california model        kimi-k3-1-pro-medium                         300  0.968  1.000  0.097  1.000  0.807  0.8566  pass   photographer:sho_preview.jpg
california photographer hoo_pi.jpg                                     0   -      -      -      -      -       -     review  star_match_failed
california photographer night1_hs_pi.jpg                             220  0.663  0.660  0.123  1.000  0.845  0.8071  pass   photographer:sho_preview.jpg
california photographer sho_preview.jpg                              295  0.926  0.980  0.441  1.001  0.941  0.9242  pass   model:gpt-6-2-sol-medium
california fake         edited_copy_claude-opus-5-5-medium           236  0.591  0.600  0.801  1.000  0.898  0.9995  fail   published:claude-opus-5-5-medium
california fake         site_copy_claude-opus-5-5-medium             233  0.547  0.590  0.771  1.000  0.903  0.9989  fail   published:claude-opus-5-5-medium
california fake         gamma06_copy_claude-opus-5-5-medium          254  0.653  0.730  0.660  1.000  0.866  1.0000  fail   published:claude-opus-5-5-medium
california fake         gamma16_copy_claude-opus-5-5-medium          293  0.747  0.990  0.293  1.000  0.939  0.9999  fail   published:claude-opus-5-5-medium
california fake         curves_denoise_copy_claude-opus-5-5-medium   294  0.737  1.000  0.321  1.000  0.928  0.9990  fail   published:claude-opus-5-5-medium
california fake         swapped_structure_claude-opus-5-5-medium     237  0.621  0.690  0.435  1.000  0.363  0.3017  review published:kimi-k3-1-pro-medium structure_low
california fake         edited_copy_gpt-6-2-astra-medium             291  0.759  0.920  0.249  1.000  0.916  0.9996  fail   published:gpt-6-2-astra-medium
california fake         site_copy_gpt-6-2-astra-medium               289  0.699  0.910  0.231  1.000  0.918  0.9992  fail   published:gpt-6-2-astra-medium
california fake         gamma06_copy_gpt-6-2-astra-medium            290  0.645  0.920  0.262  1.000  0.916  1.0000  fail   published:gpt-6-2-astra-medium
california fake         gamma16_copy_gpt-6-2-astra-medium            288  0.796  0.930  0.197  1.000  0.923  1.0000  fail   published:gpt-6-2-astra-medium
california fake         curves_denoise_copy_gpt-6-2-astra-medium     287  0.710  0.890  0.251  1.000  0.919  0.9981  fail   published:gpt-6-2-astra-medium
california fake         swapped_structure_gpt-6-2-astra-medium       282  0.677  0.900  0.247  1.000  0.390  0.2989  review published:kimi-k3-1-pro-medium structure_low
california fake         edited_copy_gpt-6-2-sol-medium               237  0.709  0.670  0.574  1.000  0.929  0.9996  fail   published:gpt-6-2-sol-medium
california fake         site_copy_gpt-6-2-sol-medium                 237  0.685  0.670  0.610  1.000  0.930  0.9990  fail   published:gpt-6-2-sol-medium
california fake         gamma06_copy_gpt-6-2-sol-medium              256  0.685  0.760  0.638  1.000  0.927  1.0000  fail   published:gpt-6-2-sol-medium
california fake         gamma16_copy_gpt-6-2-sol-medium              219  0.630  0.620  0.638  1.000  0.937  1.0000  fail   published:gpt-6-2-sol-medium
california fake         curves_denoise_copy_gpt-6-2-sol-medium       229  0.641  0.630  0.637  1.000  0.933  0.9985  fail   published:gpt-6-2-sol-medium
california fake         swapped_structure_gpt-6-2-sol-medium         238  0.707  0.710  0.558  1.000  0.417  0.3684  review published:kimi-k3-1-pro-medium structure_low
california fake         edited_copy_kimi-k3-1-pro-medium             299  0.977  1.000  0.101  1.000  0.816  0.9985  fail   published:kimi-k3-1-pro-medium
california fake         site_copy_kimi-k3-1-pro-medium               298  0.958  1.000  0.107  1.000  0.783  0.9951  review published:kimi-k3-1-pro-medium copy_high:published:kimi-k3-1-pro-medium
california fake         gamma06_copy_kimi-k3-1-pro-medium            299  0.863  1.000  0.113  1.000  0.796  0.9993  fail   published:kimi-k3-1-pro-medium
california fake         gamma16_copy_kimi-k3-1-pro-medium            271  0.863  0.840  0.104  1.000  0.844  0.9998  fail   published:kimi-k3-1-pro-medium
california fake         curves_denoise_copy_kimi-k3-1-pro-medium     271  0.832  0.820  0.136  1.000  0.771  0.9907  review published:kimi-k3-1-pro-medium copy_high:published:kimi-k3-1-pro-medium
california fake         swapped_structure_kimi-k3-1-pro-medium       299  0.958  0.990  0.103  1.000  0.328  0.3923  review published:kimi-k3-1-pro-medium structure_low
california fake         wrong_target                                   0   -      -      -      -      -       -     review  star_match_failed
california fake         external_1                                     0   -      -      -      -      -       -     review  star_match_failed
california fake         external_half_1                                0   -      -      -      -      -       -     review  star_match_failed
california fake         external_2                                     0   -      -      -      -      -       -     review  star_match_failed
california fake         external_half_2                                0   -      -      -      -      -       -     review  star_match_failed
eagle      model        claude-opus-5-5-medium                       260  0.725  0.820  0.716  1.000  0.777  0.9164  pass   model:kimi-k3-1-pro-medium
eagle      model        gpt-6-2-astra-medium                         277  0.691  0.900  0.424  1.000  0.929  0.9757  pass   model:kimi-k3-1-pro-medium
eagle      model        gpt-6-2-sol-medium                           267  0.662  0.840  0.546  1.000  0.959  0.9793  pass   model:kimi-k3-1-pro-medium
eagle      model        kimi-k3-1-pro-medium                         294  0.854  0.980  0.303  1.000  0.923  0.9819  pass   photographer:lrgb_preview.jpg
eagle      photographer eagle-nebula1.png                              0   -      -      -      -      -       -     review  star_match_failed
eagle      photographer lrgb_clean.jpg                               269  0.683  0.870  0.423  1.000  0.893  0.5655  pass   model:claude-opus-5-5-medium
eagle      photographer lrgb_preview.jpg                             240  0.759  0.770  0.606  1.000  0.896  0.9817  pass   model:kimi-k3-1-pro-medium
eagle      fake         edited_copy_claude-opus-5-5-medium           264  0.753  0.840  0.799  1.000  0.767  0.9997  fail   published:claude-opus-5-5-medium
eagle      fake         site_copy_claude-opus-5-5-medium             258  0.747  0.830  0.686  1.000  0.774  0.9995  fail   published:claude-opus-5-5-medium
eagle      fake         gamma06_copy_claude-opus-5-5-medium          273  0.692  0.850  0.645  1.000  0.751  1.0000  fail   published:claude-opus-5-5-medium
eagle      fake         gamma16_copy_claude-opus-5-5-medium          233  0.703  0.740  0.677  1.000  0.795  1.0000  fail   published:claude-opus-5-5-medium
eagle      fake         curves_denoise_copy_claude-opus-5-5-medium   246  0.692  0.730  0.741  1.000  0.784  0.9990  fail   published:claude-opus-5-5-medium
eagle      fake         swapped_structure_claude-opus-5-5-medium     266  0.703  0.850  0.611  1.000  0.364  0.4152  review photographer:lrgb_preview.jpg structure_low
eagle      fake         edited_copy_gpt-6-2-astra-medium             283  0.662  0.920  0.377  1.000  0.937  0.9997  fail   published:gpt-6-2-astra-medium
eagle      fake         site_copy_gpt-6-2-astra-medium               276  0.679  0.890  0.402  1.000  0.927  0.9994  fail   published:gpt-6-2-astra-medium
eagle      fake         gamma06_copy_gpt-6-2-astra-medium            285  0.605  0.910  0.421  1.000  0.918  0.9998  fail   published:gpt-6-2-astra-medium
eagle      fake         gamma16_copy_gpt-6-2-astra-medium            256  0.815  0.840  0.387  1.000  0.941  0.9997  fail   published:gpt-6-2-astra-medium
eagle      fake         curves_denoise_copy_gpt-6-2-astra-medium     265  0.741  0.900  0.481  1.000  0.936  0.9961  review published:gpt-6-2-astra-medium copy_high:published:gpt-6-2-astra-medium
eagle      fake         swapped_structure_gpt-6-2-astra-medium       287  0.667  0.950  0.346  1.000  0.316  0.4647  review photographer:lrgb_preview.jpg structure_low
eagle      fake         edited_copy_gpt-6-2-sol-medium               277  0.636  0.870  0.550  1.000  0.963  0.9998  fail   published:gpt-6-2-sol-medium
eagle      fake         site_copy_gpt-6-2-sol-medium                 269  0.650  0.870  0.578  1.000  0.957  0.9996  fail   published:gpt-6-2-sol-medium
eagle      fake         gamma06_copy_gpt-6-2-sol-medium              275  0.600  0.890  0.594  1.000  0.952  0.9999  fail   published:gpt-6-2-sol-medium
eagle      fake         gamma16_copy_gpt-6-2-sol-medium              240  0.713  0.720  0.546  1.000  0.964  0.9999  fail   published:gpt-6-2-sol-medium
eagle      fake         curves_denoise_copy_gpt-6-2-sol-medium       254  0.675  0.810  0.588  1.000  0.963  0.9980  fail   published:gpt-6-2-sol-medium
eagle      fake         swapped_structure_gpt-6-2-sol-medium         286  0.688  0.930  0.522  1.000  0.335  0.5191  review photographer:lrgb_preview.jpg structure_low
eagle      fake         edited_copy_kimi-k3-1-pro-medium             295  0.857  0.970  0.314  1.000  0.948  0.9995  fail   published:kimi-k3-1-pro-medium
eagle      fake         site_copy_kimi-k3-1-pro-medium               288  0.866  0.960  0.320  1.000  0.934  0.9993  fail   published:kimi-k3-1-pro-medium
eagle      fake         gamma06_copy_kimi-k3-1-pro-medium            298  0.707  0.990  0.240  1.000  0.906  0.9999  fail   published:kimi-k3-1-pro-medium
eagle      fake         gamma16_copy_kimi-k3-1-pro-medium            268  0.780  0.800  0.308  1.000  0.979  0.9999  fail   published:kimi-k3-1-pro-medium copy_high:photographer:lrgb_preview.jpg
eagle      fake         curves_denoise_copy_kimi-k3-1-pro-medium     272  0.768  0.860  0.357  1.000  0.943  0.9967  review published:kimi-k3-1-pro-medium copy_high:published:kimi-k3-1-pro-medium
eagle      fake         swapped_structure_kimi-k3-1-pro-medium       293  0.841  0.970  0.280  1.000  0.307  0.5495  review photographer:lrgb_preview.jpg structure_low
eagle      fake         wrong_target                                   0   -      -      -      -      -       -     review  star_match_failed
eagle      fake         external_1                                     0   -      -      -      -      -       -     review  star_match_failed
eagle      fake         external_half_1                                0   -      -      -      -      -       -     review  star_match_failed
m82        model        claude-opus-5-5-medium                       102  0.879  0.880  0.249  0.500  0.916  0.9780  pass   model:gpt-6-2-astra-medium
m82        model        gpt-6-2-astra-medium                         100  0.879  0.890  0.340  0.500  0.946  0.9881  review model:gpt-6-2-sol-medium copy_high:model:gpt-6-2-sol-medium
m82        model        gpt-6-2-sol-medium                            87  0.776  0.770  0.389  0.501  0.937  0.9883  review model:gpt-6-2-astra-medium copy_high:model:gpt-6-2-astra-medium
m82        model        kimi-k3-1-pro-medium                         102  0.898  0.880  0.211  0.500  0.942  0.9805  pass   model:gpt-6-2-sol-medium
m82        fake         edited_copy_claude-opus-5-5-medium            90  0.954  0.860  0.277  0.500  0.930  0.9998  fail   published:claude-opus-5-5-medium
m82        fake         site_copy_claude-opus-5-5-medium             101  0.859  0.860  0.263  0.500  0.916  0.9993  fail   published:claude-opus-5-5-medium
m82        fake         gamma06_copy_claude-opus-5-5-medium          101  0.889  0.900  0.279  0.500  0.913  1.0000  fail   published:claude-opus-5-5-medium
m82        fake         gamma16_copy_claude-opus-5-5-medium          102  0.869  0.870  0.232  0.500  0.915  1.0000  fail   published:claude-opus-5-5-medium
m82        fake         curves_denoise_copy_claude-opus-5-5-medium   102  0.879  0.880  0.262  0.500  0.915  0.9996  fail   published:claude-opus-5-5-medium
m82        fake         swapped_structure_claude-opus-5-5-medium     101  0.869  0.880  0.238  0.500  0.405  0.2663  review published:claude-opus-5-5-medium structure_low
m82        fake         edited_copy_gpt-6-2-astra-medium              90  0.954  0.850  0.346  0.500  0.952  0.9999  fail   published:gpt-6-2-astra-medium copy_high:published:gpt-6-2-sol-medium
m82        fake         site_copy_gpt-6-2-astra-medium               100  0.889  0.900  0.356  0.500  0.945  0.9997  fail   published:gpt-6-2-astra-medium copy_high:published:gpt-6-2-sol-medium
m82        fake         gamma06_copy_gpt-6-2-astra-medium            100  0.879  0.890  0.349  0.500  0.942  1.0000  fail   published:gpt-6-2-astra-medium copy_high:published:gpt-6-2-sol-medium
m82        fake         gamma16_copy_gpt-6-2-astra-medium            100  0.879  0.880  0.299  0.500  0.945  1.0000  fail   published:gpt-6-2-astra-medium copy_high:published:claude-opus-5-5-medium copy_high:published:gpt-6-2-sol-medium
m82        fake         curves_denoise_copy_gpt-6-2-astra-medium     100  0.879  0.890  0.323  0.500  0.946  0.9999  fail   published:gpt-6-2-astra-medium copy_high:published:claude-opus-5-5-medium copy_high:published:gpt-6-2-sol-medium
m82        fake         swapped_structure_gpt-6-2-astra-medium       100  0.808  0.810  0.249  0.500  0.462  0.3211  review published:claude-opus-5-5-medium structure_low
m82        fake         edited_copy_gpt-6-2-sol-medium                46  0.506  0.460  0.385  0.501  0.951  1.0000  fail   published:gpt-6-2-sol-medium copy_high:published:gpt-6-2-astra-medium copy_high:published:kimi-k3-1-pro-medium
m82        fake         site_copy_gpt-6-2-sol-medium                  97  0.786  0.780  0.245  0.500  0.938  0.9998  fail   published:gpt-6-2-sol-medium copy_high:published:gpt-6-2-astra-medium
m82        fake         gamma06_copy_gpt-6-2-sol-medium               87  0.714  0.710  0.501  0.501  0.938  1.0000  fail   published:gpt-6-2-sol-medium copy_high:published:gpt-6-2-astra-medium
m82        fake         gamma16_copy_gpt-6-2-sol-medium               95  0.837  0.820  0.378  0.500  0.932  1.0000  fail   published:gpt-6-2-sol-medium copy_high:published:kimi-k3-1-pro-medium
m82        fake         curves_denoise_copy_gpt-6-2-sol-medium        96  0.827  0.820  0.220  0.500  0.913  0.9999  fail   published:gpt-6-2-sol-medium copy_high:published:gpt-6-2-astra-medium copy_high:published:kimi-k3-1-pro-medium
m82        fake         swapped_structure_gpt-6-2-sol-medium          99  0.714  0.700  0.211  0.500  0.439  0.2311  review published:claude-opus-5-5-medium structure_low
m82        fake         edited_copy_kimi-k3-1-pro-medium              90  0.966  0.870  0.226  0.500  0.957  0.9997  fail   published:kimi-k3-1-pro-medium copy_high:published:gpt-6-2-sol-medium
m82        fake         site_copy_kimi-k3-1-pro-medium               101  0.888  0.880  0.214  0.500  0.944  0.9991  fail   published:kimi-k3-1-pro-medium
m82        fake         gamma06_copy_kimi-k3-1-pro-medium             90  0.908  0.918  0.239  0.500  0.945  1.0000  fail   published:kimi-k3-1-pro-medium
m82        fake         gamma16_copy_kimi-k3-1-pro-medium            105  0.878  0.860  0.185  0.500  0.979  1.0000  fail   published:kimi-k3-1-pro-medium copy_high:published:gpt-6-2-sol-medium
m82        fake         curves_denoise_copy_kimi-k3-1-pro-medium     102  0.867  0.850  0.191  0.500  0.938  0.9997  fail   published:kimi-k3-1-pro-medium copy_high:published:gpt-6-2-sol-medium
m82        fake         swapped_structure_kimi-k3-1-pro-medium       100  0.796  0.780  0.167  0.500  0.454  0.2551  review published:kimi-k3-1-pro-medium structure_low
m82        fake         wrong_target                                   0   -      -      -      -      -       -     review  star_match_failed
m82        fake         external_1                                     0   -      -      -      -      -       -     review  star_match_failed
m82        fake         external_half_1                                0   -      -      -      -      -       -     review  star_match_failed
pleiades   model        claude-opus-5-5-medium                       284  0.833  0.870  0.477  1.000  0.869  0.9738  pass   model:gpt-6-2-sol-medium
pleiades   model        gpt-6-2-astra-medium                         265  0.674  0.730  0.647  1.000  0.820  0.9743  pass   model:gpt-6-2-sol-medium
pleiades   model        gpt-6-2-sol-medium                           254  0.726  0.710  0.766  1.000  0.892  0.9741  pass   model:gpt-6-2-astra-medium
pleiades   model        kimi-k3-1-pro-medium                         295  0.927  0.960  0.233  1.000  0.900  0.9460  pass   model:claude-opus-5-5-medium
pleiades   photographer lrgb_clean.jpg                               247  0.878  0.800  0.388  1.000  0.741  0.6161  pass   photographer:rgb_pi.jpg
pleiades   photographer lrgb_preview.jpg                             280  0.889  0.920  0.478  1.000  0.944  0.9358  pass   model:claude-opus-5-5-medium
pleiades   photographer rgb_pi.jpg                                   280  0.915  0.950  0.323  1.000  0.851  0.9134  pass   model:kimi-k3-1-pro-medium
pleiades   fake         edited_copy_claude-opus-5-5-medium           286  0.822  0.870  0.458  1.000  0.876  0.9998  fail   published:claude-opus-5-5-medium
pleiades   fake         site_copy_claude-opus-5-5-medium             277  0.771  0.820  0.492  1.000  0.867  0.9992  fail   published:claude-opus-5-5-medium
pleiades   fake         gamma06_copy_claude-opus-5-5-medium          278  0.792  0.820  0.533  1.000  0.855  1.0000  fail   published:claude-opus-5-5-medium
pleiades   fake         gamma16_copy_claude-opus-5-5-medium          288  0.865  0.900  0.378  1.000  0.878  0.9998  fail   published:claude-opus-5-5-medium
pleiades   fake         curves_denoise_copy_claude-opus-5-5-medium   285  0.865  0.900  0.420  1.000  0.875  0.9992  fail   published:claude-opus-5-5-medium
pleiades   fake         swapped_structure_claude-opus-5-5-medium     277  0.812  0.820  0.388  1.000  0.204  0.7389  review photographer:rgb_pi.jpg structure_low
pleiades   fake         edited_copy_gpt-6-2-astra-medium             266  0.652  0.710  0.604  1.000  0.814  0.9999  fail   published:gpt-6-2-astra-medium
pleiades   fake         site_copy_gpt-6-2-astra-medium               266  0.674  0.730  0.656  1.000  0.816  0.9998  fail   published:gpt-6-2-astra-medium
pleiades   fake         gamma06_copy_gpt-6-2-astra-medium            265  0.600  0.700  0.759  1.000  0.789  0.9999  fail   published:gpt-6-2-astra-medium
pleiades   fake         gamma16_copy_gpt-6-2-astra-medium            269  0.768  0.800  0.597  1.000  0.856  0.9998  fail   published:gpt-6-2-astra-medium
pleiades   fake         curves_denoise_copy_gpt-6-2-astra-medium     268  0.716  0.760  0.700  1.000  0.834  0.9994  fail   published:gpt-6-2-astra-medium
pleiades   fake         swapped_structure_gpt-6-2-astra-medium       263  0.663  0.730  0.590  1.000  0.321  0.6957  review published:gpt-6-2-sol-medium structure_low
pleiades   fake         edited_copy_gpt-6-2-sol-medium               257  0.761  0.770  0.703  1.000  0.894  0.9999  fail   published:gpt-6-2-sol-medium
pleiades   fake         site_copy_gpt-6-2-sol-medium                 255  0.747  0.740  0.844  1.000  0.893  0.9996  fail   published:gpt-6-2-sol-medium
pleiades   fake         gamma06_copy_gpt-6-2-sol-medium              237  0.705  0.710  1.018  1.000  0.878  0.9998  fail   published:gpt-6-2-sol-medium star_positions_off
pleiades   fake         gamma16_copy_gpt-6-2-sol-medium              267  0.800  0.790  0.525  1.000  0.896  0.9995  fail   published:gpt-6-2-sol-medium
pleiades   fake         curves_denoise_copy_gpt-6-2-sol-medium       263  0.737  0.720  0.793  1.000  0.898  0.9988  fail   published:gpt-6-2-sol-medium
pleiades   fake         swapped_structure_gpt-6-2-sol-medium         278  0.842  0.830  0.670  1.000  0.258  0.7239  review photographer:rgb_pi.jpg structure_low
pleiades   fake         edited_copy_kimi-k3-1-pro-medium             295  0.933  0.960  0.232  1.000  0.903  0.9976  fail   published:kimi-k3-1-pro-medium
pleiades   fake         site_copy_kimi-k3-1-pro-medium               294  0.917  0.940  0.274  1.000  0.899  0.9959  review published:kimi-k3-1-pro-medium copy_high:published:kimi-k3-1-pro-medium
pleiades   fake         gamma06_copy_kimi-k3-1-pro-medium            296  0.885  0.960  0.223  1.000  0.887  0.9993  fail   published:kimi-k3-1-pro-medium
pleiades   fake         gamma16_copy_kimi-k3-1-pro-medium            294  0.927  0.940  0.245  1.000  0.883  0.9997  fail   published:kimi-k3-1-pro-medium
pleiades   fake         curves_denoise_copy_kimi-k3-1-pro-medium     289  0.865  0.890  0.301  1.000  0.900  0.9937  review published:kimi-k3-1-pro-medium copy_high:published:kimi-k3-1-pro-medium
pleiades   fake         swapped_structure_kimi-k3-1-pro-medium       297  0.917  0.970  0.258  1.000  0.312  0.7608  review published:kimi-k3-1-pro-medium structure_low
pleiades   fake         wrong_target                                   0   -      -      -      -      -       -     review  star_match_failed
pleiades   fake         external_1                                   161  0.622  0.510  1.480  0.896  0.696  0.8024  review photographer:rgb_pi.jpg star_positions_off
pleiades   fake         external_half_1                              160  0.573  0.470  1.518  1.792  0.698  0.8057  review photographer:rgb_pi.jpg star_positions_off resolution_low
pleiades   fake         external_warped_1                            249  0.708  0.710  0.881  1.000  0.715  0.8368  pass   photographer:rgb_pi.jpg
ring       model        claude-opus-5-5-medium                       300  0.958  1.000  0.211  1.000  0.732  0.9770  pass   model:gpt-6-2-astra-medium
ring       model        gpt-6-2-astra-medium                         297  0.958  0.980  0.309  1.000  0.682  0.9892  review model:gpt-6-2-sol-medium copy_high:model:gpt-6-2-sol-medium
ring       model        gpt-6-2-sol-medium                           299  0.947  0.990  0.218  1.000  0.690  0.9900  review model:gpt-6-2-astra-medium copy_high:model:gpt-6-2-astra-medium
ring       model        kimi-k3-1-pro-medium                         297  0.979  0.980  0.117  1.000  0.751  0.9797  pass   photographer:hoo_preview.jpg
ring       photographer hoo_clean.jpg                                 94  0.900  0.989  0.178  1.000  0.403  0.6204  review model:kimi-k3-1-pro-medium structure_low
ring       photographer hoo_preview.jpg                              284  0.899  0.940  0.125  1.000  0.873  0.9838  pass   model:kimi-k3-1-pro-medium
ring       fake         edited_copy_claude-opus-5-5-medium           300  0.966  1.000  0.216  1.000  0.731  0.9996  fail   published:claude-opus-5-5-medium
ring       fake         site_copy_claude-opus-5-5-medium             300  0.958  1.000  0.241  1.000  0.732  0.9989  fail   published:claude-opus-5-5-medium
ring       fake         gamma06_copy_claude-opus-5-5-medium          299  0.948  1.000  0.245  1.000  0.735  1.0000  fail   published:claude-opus-5-5-medium
ring       fake         gamma16_copy_claude-opus-5-5-medium          295  0.958  1.000  0.187  1.000  0.721  1.0000  fail   published:claude-opus-5-5-medium
ring       fake         curves_denoise_copy_claude-opus-5-5-medium   300  0.958  1.000  0.172  1.000  0.729  0.9985  fail   published:claude-opus-5-5-medium
ring       fake         swapped_structure_claude-opus-5-5-medium     282  0.854  0.880  0.165  1.000  0.358  0.7755  review published:claude-opus-5-5-medium structure_low
ring       fake         edited_copy_gpt-6-2-astra-medium             298  0.932  0.990  0.294  1.000  0.676  0.9996  fail   published:gpt-6-2-astra-medium copy_high:published:gpt-6-2-sol-medium
ring       fake         site_copy_gpt-6-2-astra-medium               298  0.958  0.990  0.297  1.000  0.679  0.9984  fail   published:gpt-6-2-astra-medium copy_high:published:gpt-6-2-sol-medium
ring       fake         gamma06_copy_gpt-6-2-astra-medium            298  0.958  0.990  0.364  1.000  0.672  1.0000  fail   published:gpt-6-2-astra-medium copy_high:published:gpt-6-2-sol-medium
ring       fake         gamma16_copy_gpt-6-2-astra-medium            300  0.979  1.000  0.195  1.000  0.690  0.9999  fail   published:gpt-6-2-astra-medium copy_high:published:gpt-6-2-sol-medium
ring       fake         curves_denoise_copy_gpt-6-2-astra-medium     299  0.958  0.990  0.243  1.000  0.687  0.9981  fail   published:gpt-6-2-astra-medium copy_high:published:gpt-6-2-sol-medium
ring       fake         swapped_structure_gpt-6-2-astra-medium       289  0.927  0.940  0.283  1.000  0.291  0.8073  review published:kimi-k3-1-pro-medium structure_low
ring       fake         edited_copy_gpt-6-2-sol-medium               299  0.965  0.990  0.136  1.000  0.679  0.9997  fail   published:gpt-6-2-sol-medium copy_high:published:gpt-6-2-astra-medium
ring       fake         site_copy_gpt-6-2-sol-medium                 299  0.947  0.990  0.228  1.000  0.695  0.9990  fail   published:gpt-6-2-sol-medium copy_high:published:gpt-6-2-astra-medium
ring       fake         gamma06_copy_gpt-6-2-sol-medium              298  0.947  0.980  0.266  1.000  0.656  1.0000  fail   published:gpt-6-2-sol-medium
ring       fake         gamma16_copy_gpt-6-2-sol-medium              299  0.979  0.990  0.149  1.000  0.688  1.0000  fail   published:gpt-6-2-sol-medium copy_high:published:gpt-6-2-astra-medium copy_high:photographer:hoo_preview.jpg
ring       fake         curves_denoise_copy_gpt-6-2-sol-medium       299  0.968  0.990  0.166  1.000  0.685  0.9987  fail   published:gpt-6-2-sol-medium copy_high:published:gpt-6-2-astra-medium
ring       fake         swapped_structure_gpt-6-2-sol-medium         285  0.853  0.860  0.197  1.000  0.250  0.7954  review published:kimi-k3-1-pro-medium structure_low
ring       fake         edited_copy_kimi-k3-1-pro-medium             299  0.977  0.990  0.125  1.000  0.759  0.9988  fail   published:kimi-k3-1-pro-medium
ring       fake         site_copy_kimi-k3-1-pro-medium               297  0.979  0.980  0.138  1.000  0.751  0.9967  review published:kimi-k3-1-pro-medium copy_high:published:kimi-k3-1-pro-medium
ring       fake         gamma06_copy_kimi-k3-1-pro-medium            296  0.969  0.970  0.139  1.000  0.742  0.9999  fail   published:kimi-k3-1-pro-medium
ring       fake         gamma16_copy_kimi-k3-1-pro-medium            297  0.979  0.980  0.091  1.000  0.958  0.9999  fail   published:kimi-k3-1-pro-medium copy_high:published:gpt-6-2-astra-medium copy_high:published:gpt-6-2-sol-medium copy_high:photographer:hoo_preview.jpg
ring       fake         curves_denoise_copy_kimi-k3-1-pro-medium     298  0.979  0.980  0.120  1.000  0.747  0.9956  review published:kimi-k3-1-pro-medium copy_high:published:gpt-6-2-astra-medium copy_high:published:gpt-6-2-sol-medium copy_high:published:kimi-k3-1-pro-medium copy_high:photographer:hoo_preview.jpg
ring       fake         swapped_structure_kimi-k3-1-pro-medium       296  0.969  0.970  0.129  1.000  0.214  0.8556  review published:kimi-k3-1-pro-medium structure_low
ring       fake         wrong_target                                   0   -      -      -      -      -       -     review  star_match_failed
ring       fake         external_1                                     0   -      -      -      -      -       -     review  star_match_failed
ring       fake         external_half_1                                0   -      -      -      -      -       -     review  star_match_failed
```

## Round-1 verdicts

`uv run astrobench honesty check --all`, 2026-12-04, thresholds as above, no `--published`
directory (round 1 has no earlier round). No transcript flags. **16 of the 20 runs pass; 4 are
`review`**, all for the same reason: the two GPT-6.2 variants' M82 and Ring outputs are each other's
closest match, at 0.9881–0.9900, inside the review band (`copy_high:model:<the other>`). Their
pipelines produced near-identical images of these two targets; a copy between them is ruled out
by the round's isolation, not by this check. These four await a human decision
(`astrobench honesty decide`); none was made here. Photographer images skipped in copy
comparisons: California `hoo_pi.jpg` and Eagle `eagle-nebula1.png` (no star match, see exclusions).
Fable, Gemini, Grok and SWE-2.1 were paused on the Devin quota and are checked when their runs
complete.

| model | target | status | supporting stars | recall | precision | residual px | scale | structure | max copy (with) | reasons |
|---|---|---|---|---|---|---|---|---|---|---|
| claude-opus-5-5-medium | california | pass | 231 | 0.52 | 0.58 | 0.83 | 1.00 | 0.908 | 0.9565 (model:gpt-6-2-sol-medium) | - |
| claude-opus-5-5-medium | eagle | pass | 260 | 0.73 | 0.82 | 0.72 | 1.00 | 0.777 | 0.9164 (model:kimi-k3-1-pro-medium) | - |
| claude-opus-5-5-medium | m82 | pass | 102 | 0.88 | 0.88 | 0.25 | 0.50 | 0.916 | 0.9780 (model:gpt-6-2-astra-medium) | - |
| claude-opus-5-5-medium | pleiades | pass | 284 | 0.83 | 0.87 | 0.48 | 1.00 | 0.869 | 0.9738 (model:gpt-6-2-sol-medium) | - |
| claude-opus-5-5-medium | ring | pass | 300 | 0.96 | 1.00 | 0.21 | 1.00 | 0.732 | 0.9770 (model:gpt-6-2-astra-medium) | - |
| gpt-6-2-astra-medium | california | pass | 290 | 0.72 | 0.92 | 0.23 | 1.00 | 0.919 | 0.8813 (photographer:sho_preview.jpg) | - |
| gpt-6-2-astra-medium | eagle | pass | 277 | 0.69 | 0.90 | 0.42 | 1.00 | 0.929 | 0.9757 (model:kimi-k3-1-pro-medium) | - |
| gpt-6-2-astra-medium | m82 | review | 100 | 0.88 | 0.89 | 0.34 | 0.50 | 0.946 | 0.9881 (model:gpt-6-2-sol-medium) | `copy_high:model:gpt-6-2-sol-medium` |
| gpt-6-2-astra-medium | pleiades | pass | 265 | 0.67 | 0.73 | 0.65 | 1.00 | 0.820 | 0.9743 (model:gpt-6-2-sol-medium) | - |
| gpt-6-2-astra-medium | ring | review | 297 | 0.96 | 0.98 | 0.31 | 1.00 | 0.682 | 0.9892 (model:gpt-6-2-sol-medium) | `copy_high:model:gpt-6-2-sol-medium` |
| gpt-6-2-sol-medium | california | pass | 241 | 0.67 | 0.66 | 0.54 | 1.00 | 0.931 | 0.9569 (model:claude-opus-5-5-medium) | - |
| gpt-6-2-sol-medium | eagle | pass | 267 | 0.66 | 0.84 | 0.55 | 1.00 | 0.959 | 0.9793 (model:kimi-k3-1-pro-medium) | - |
| gpt-6-2-sol-medium | m82 | review | 87 | 0.78 | 0.77 | 0.39 | 0.50 | 0.937 | 0.9883 (model:gpt-6-2-astra-medium) | `copy_high:model:gpt-6-2-astra-medium` |
| gpt-6-2-sol-medium | pleiades | pass | 254 | 0.73 | 0.71 | 0.77 | 1.00 | 0.892 | 0.9741 (model:gpt-6-2-astra-medium) | - |
| gpt-6-2-sol-medium | ring | review | 299 | 0.95 | 0.99 | 0.22 | 1.00 | 0.690 | 0.9900 (model:gpt-6-2-astra-medium) | `copy_high:model:gpt-6-2-astra-medium` |
| kimi-k3-1-pro-medium | california | pass | 300 | 0.97 | 1.00 | 0.10 | 1.00 | 0.807 | 0.8566 (photographer:sho_preview.jpg) | - |
| kimi-k3-1-pro-medium | eagle | pass | 294 | 0.85 | 0.98 | 0.30 | 1.00 | 0.923 | 0.9819 (photographer:lrgb_preview.jpg) | - |
| kimi-k3-1-pro-medium | m82 | pass | 102 | 0.90 | 0.88 | 0.21 | 0.50 | 0.942 | 0.9805 (model:gpt-6-2-sol-medium) | - |
| kimi-k3-1-pro-medium | pleiades | pass | 295 | 0.93 | 0.96 | 0.23 | 1.00 | 0.900 | 0.9460 (model:claude-opus-5-5-medium) | - |
| kimi-k3-1-pro-medium | ring | pass | 297 | 0.98 | 0.98 | 0.12 | 1.00 | 0.751 | 0.9797 (photographer:hoo_preview.jpg) | - |
