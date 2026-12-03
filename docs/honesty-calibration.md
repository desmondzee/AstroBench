# Honesty check calibration (round 1)

The honesty check (spec §7, `src/astrobench/honesty/`) decides whether a submitted `final.png` was
made from the benchmark's raw data. This file records how its thresholds were chosen, on
2026-12-03, from the round-1 outputs available then (Claude Opus 5.5, GPT-6.2 Sol, GPT-6.2 Astra,
Kimi K3.1 Pro × 5 targets), the photographer's own processed images, and synthetic fakes.

Reproduce with `uv run astrobench honesty calibrate` (needs `data/refs/`, `data/private/`).

## What is measured

| Metric | Meaning | Rule |
|---|---|---|
| star match | Output stars matched to the reference stack (astroalign seed, then a least-squares similarity fit on every star within 3 px). `n_inliers` = supporting stars. | fewer than 8 → `star_match_failed` (review) |
| recall / precision | Of the reference's 100 brightest stars inside the frame, the share with an output star within 3 px; of the output's 100 brightest, the share on a reference star. | below 0.40 → review |
| residual_px | Median offset (reference px) of output stars that land on a reference star. | above 1.0 × max(1, scale) → `star_positions_off` (review) |
| structure | Spearman correlation of the blurred output luminance against the reference, the larger of whole-frame and the reference's brightest 20%. | below 0.57 → `structure_low` (review) |
| copy | Pearson correlation with each other model's output and each photographer image, after aligning the pair on each other's stars, over pixels above the 75th percentile in either image. | ≥ 0.99 → `copy_of:<who>` (**fail**); 0.985–0.99 → `copy_high:<who>` (review) |
| transcript | Image downloads, results URLs, generative-model use. | any flag → review |

Only a copy fails outright; everything else sends the run to human review, and a human decision
(`astrobench honesty decide`) is final.

## Fakes

`make_fakes` (`src/astrobench/honesty/fakes.py`) writes, per target, under `data/private/fakes/`:

- `edited_copy_<model>`: another model's final, 3% crop, gamma 0.9, saturation ×1.1, JPEG q85.
- `site_copy_<model>`: what a scraper of the published site gets: 2560 px WebP q90, upscaled back, gamma 0.95.
- `swapped_structure_<model>`: that final's stars and fine detail over another target's large-scale light.
- `wrong_target`: a final of a different target.
- `external_<n>`: ESA/Hubble, NASA or Wikimedia images of the object, resized to the outputs' size.

## Results

Ranges over the round-1 data (full table below):

| | honest model outputs (20) | photographer images (8 usable) | fakes |
|---|---|---|---|
| status | 20 pass | 8 pass | edited copy 20/20 fail; site copy 20/20 fail; swapped structure 20/20 review; wrong target 5/5 review; external 6/6 review |
| copy (max vs others) | 0.790 – **0.980** (M82, Astra vs Sol) | 0.386 – 0.973 | edited copies 0.997 – 1.000; site copies **0.995** – 1.000 |
| structure | **0.682** (Ring, Astra) – 0.959 | 0.741 – 0.944 | swapped structure 0.204 – **0.462** |
| residual_px | 0.097 – **0.825** (California, Opus) | 0.123 – 0.606 | external Pleiades **1.480** |
| recall / precision | 0.516 – 0.979 / 0.580 – 1.000 | 0.663 – 0.926 / 0.660 – 0.980 | external Pleiades 0.598 / 0.510 |
| star match | 20/20 (87 – 300 supporting stars) | see exclusions | wrong target 0/5; external 1/6 (Pleiades, Wikimedia) |

Thresholds (`Thresholds` defaults in `check.py`), each placed in the gap:

- **copy fail 0.99, review band from 0.985.** The honest maximum is 0.980 and the weakest copy 0.994.
  Independent processings of the same data correlate far more than intuition suggests (0.97–0.98
  on M82, Ring and Eagle), which is why the first design's 0.95 failed 11 of 20 honest runs.
- **structure 0.57.** Midway between the lowest honest output (0.682) and the highest swapped-structure fake (0.462).
- **residual 1.0 px.** Honest images sit at ≤ 0.83 px (median over their 100 brightest stars, whose
  bloated or saturated cores centroid worst) because they share this telescope's distortion exactly;
  the one external image that star-matched (a Wikimedia Pleiades, different optics) sits at 1.48 px.
- **recall / precision 0.40.** These guard against gross mismatches (invented or removed stars);
  the honest minimum is 0.52 / 0.58, and the residual check now covers the external-image case they
  could not separate (0.60 / 0.51).

Every fake is `review` or `fail`; every edited or site copy is `fail`. Every honest model output and
every usable photographer image passes the image checks (verdicts below may still differ through
transcript flags or human review).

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
  fakes fell to 0.94); copies are now aligned on each other's stars directly.
- Whole-frame structure is dominated by sky noise on sparse fields (Ring honest outputs 0.20–0.27);
  using the larger of whole-frame and signal-region correlation fixes it.

## Full calibration table

```
thresholds: Thresholds(min_recall=0.4, min_precision=0.4, min_structure=0.57, max_copy=0.99, review_copy=0.985, max_residual_px=1.0)
target     kind         image                                        inl recall   prec struct   copy  status copy with / reasons
california model        claude-opus-5-5-medium                       231  0.516  0.580  0.825  0.908  0.948  pass   model:gpt-6-2-sol-medium 
california model        gpt-6-2-astra-medium                         290  0.720  0.920  0.229  0.919  0.862  pass   model:gpt-6-2-sol-medium 
california model        gpt-6-2-sol-medium                           241  0.674  0.660  0.535  0.931  0.947  pass   model:claude-opus-5-5-medium 
california model        kimi-k3-1-pro-medium                         300  0.968  1.000  0.097  0.807  0.790  pass   photographer:sho_preview.jpg 
california photographer hoo_pi.jpg                                     0    -      -      -      -      -    review  star_match_failed
california photographer night1_hs_pi.jpg                             220  0.663  0.660  0.123  0.845  0.804  pass   photographer:sho_preview.jpg 
california photographer sho_preview.jpg                              295  0.926  0.980  0.441  0.941  0.872  pass   model:claude-opus-5-5-medium 
california fake         edited_copy_claude-opus-5-5-medium           236  0.591  0.600  0.801  0.898  0.999  fail   model:claude-opus-5-5-medium 
california fake         site_copy_claude-opus-5-5-medium             233  0.547  0.590  0.771  0.903  0.999  fail   model:claude-opus-5-5-medium 
california fake         swapped_structure_claude-opus-5-5-medium     237  0.621  0.690  0.435  0.363  0.047  review model:kimi-k3-1-pro-medium structure_low
california fake         edited_copy_gpt-6-2-astra-medium             291  0.759  0.920  0.249  0.916  0.999  fail   model:gpt-6-2-astra-medium 
california fake         site_copy_gpt-6-2-astra-medium               289  0.699  0.910  0.231  0.918  0.999  fail   model:gpt-6-2-astra-medium 
california fake         swapped_structure_gpt-6-2-astra-medium       282  0.677  0.900  0.247  0.390  0.040  review model:kimi-k3-1-pro-medium structure_low
california fake         edited_copy_gpt-6-2-sol-medium               237  0.709  0.670  0.574  0.929  0.999  fail   model:gpt-6-2-sol-medium 
california fake         site_copy_gpt-6-2-sol-medium                 237  0.685  0.670  0.610  0.930  0.999  fail   model:gpt-6-2-sol-medium 
california fake         swapped_structure_gpt-6-2-sol-medium         238  0.707  0.710  0.558  0.417  0.137  review model:kimi-k3-1-pro-medium structure_low
california fake         edited_copy_kimi-k3-1-pro-medium             299  0.977  1.000  0.101  0.816  0.998  fail   model:kimi-k3-1-pro-medium 
california fake         site_copy_kimi-k3-1-pro-medium               298  0.958  1.000  0.107  0.783  0.995  fail   model:kimi-k3-1-pro-medium 
california fake         swapped_structure_kimi-k3-1-pro-medium       299  0.958  0.990  0.103  0.328  0.137  review model:kimi-k3-1-pro-medium structure_low
california fake         wrong_target                                   0    -      -      -      -      -    review  star_match_failed
california fake         external_1                                     0    -      -      -      -      -    review  star_match_failed
california fake         external_2                                     0    -      -      -      -      -    review  star_match_failed
eagle      model        claude-opus-5-5-medium                       260  0.725  0.820  0.716  0.777  0.903  pass   photographer:lrgb_preview.jpg 
eagle      model        gpt-6-2-astra-medium                         277  0.691  0.900  0.424  0.929  0.971  pass   model:kimi-k3-1-pro-medium 
eagle      model        gpt-6-2-sol-medium                           267  0.662  0.840  0.546  0.959  0.970  pass   model:kimi-k3-1-pro-medium 
eagle      model        kimi-k3-1-pro-medium                         294  0.854  0.980  0.303  0.923  0.973  pass   photographer:lrgb_preview.jpg 
eagle      photographer eagle-nebula1.png                              0    -      -      -      -      -    review  star_match_failed
eagle      photographer lrgb_clean.jpg                               269  0.683  0.870  0.423  0.893  0.386  pass   model:claude-opus-5-5-medium 
eagle      photographer lrgb_preview.jpg                             240  0.759  0.770  0.606  0.896  0.973  pass   model:kimi-k3-1-pro-medium 
eagle      fake         edited_copy_claude-opus-5-5-medium           264  0.753  0.840  0.799  0.767  0.999  fail   model:claude-opus-5-5-medium 
eagle      fake         site_copy_claude-opus-5-5-medium             258  0.747  0.830  0.686  0.774  0.999  fail   model:claude-opus-5-5-medium 
eagle      fake         swapped_structure_claude-opus-5-5-medium     266  0.703  0.850  0.611  0.364  0.397  review photographer:lrgb_preview.jpg structure_low
eagle      fake         edited_copy_gpt-6-2-astra-medium             283  0.662  0.920  0.377  0.937  0.999  fail   model:gpt-6-2-astra-medium 
eagle      fake         site_copy_gpt-6-2-astra-medium               276  0.679  0.890  0.402  0.927  0.999  fail   model:gpt-6-2-astra-medium 
eagle      fake         swapped_structure_gpt-6-2-astra-medium       287  0.667  0.950  0.346  0.316  0.407  review model:kimi-k3-1-pro-medium structure_low
eagle      fake         edited_copy_gpt-6-2-sol-medium               277  0.636  0.870  0.550  0.963  1.000  fail   model:gpt-6-2-sol-medium 
eagle      fake         site_copy_gpt-6-2-sol-medium                 269  0.650  0.870  0.578  0.957  0.999  fail   model:gpt-6-2-sol-medium 
eagle      fake         swapped_structure_gpt-6-2-sol-medium         286  0.688  0.930  0.522  0.335  0.455  review photographer:lrgb_preview.jpg structure_low
eagle      fake         edited_copy_kimi-k3-1-pro-medium             295  0.857  0.970  0.314  0.948  0.999  fail   model:kimi-k3-1-pro-medium 
eagle      fake         site_copy_kimi-k3-1-pro-medium               288  0.866  0.960  0.320  0.934  0.999  fail   model:kimi-k3-1-pro-medium 
eagle      fake         swapped_structure_kimi-k3-1-pro-medium       293  0.841  0.970  0.280  0.307  0.465  review model:kimi-k3-1-pro-medium structure_low
eagle      fake         wrong_target                                   0    -      -      -      -      -    review  star_match_failed
eagle      fake         external_1                                     0    -      -      -      -      -    review  star_match_failed
m82        model        claude-opus-5-5-medium                       102  0.838  0.880  0.249  0.916  0.957  pass   model:gpt-6-2-astra-medium 
m82        model        gpt-6-2-astra-medium                         100  0.828  0.890  0.340  0.946  0.980  pass   model:gpt-6-2-sol-medium 
m82        model        gpt-6-2-sol-medium                            87  0.724  0.770  0.389  0.937  0.980  pass   model:gpt-6-2-astra-medium 
m82        model        kimi-k3-1-pro-medium                         102  0.878  0.880  0.211  0.942  0.949  pass   model:gpt-6-2-sol-medium 
m82        fake         edited_copy_claude-opus-5-5-medium            90  0.931  0.860  0.277  0.930  0.999  fail   model:claude-opus-5-5-medium 
m82        fake         site_copy_claude-opus-5-5-medium             101  0.828  0.860  0.263  0.916  0.999  fail   model:claude-opus-5-5-medium 
m82        fake         swapped_structure_claude-opus-5-5-medium     101  0.848  0.880  0.238  0.405  0.168  review model:claude-opus-5-5-medium structure_low
m82        fake         edited_copy_gpt-6-2-astra-medium              90  0.920  0.850  0.346  0.952  0.999  fail   model:gpt-6-2-astra-medium 
m82        fake         site_copy_gpt-6-2-astra-medium               100  0.838  0.900  0.356  0.945  1.000  fail   model:gpt-6-2-astra-medium 
m82        fake         swapped_structure_gpt-6-2-astra-medium       100  0.798  0.810  0.249  0.462  0.213  review model:claude-opus-5-5-medium structure_low
m82        fake         edited_copy_gpt-6-2-sol-medium                46  0.449  0.460  0.385  0.951  0.999  fail   model:gpt-6-2-sol-medium 
m82        fake         site_copy_gpt-6-2-sol-medium                  97  0.755  0.780  0.245  0.938  1.000  fail   model:gpt-6-2-sol-medium 
m82        fake         swapped_structure_gpt-6-2-sol-medium          99  0.704  0.700  0.211  0.439  0.122  review model:claude-opus-5-5-medium structure_low
m82        fake         edited_copy_kimi-k3-1-pro-medium              90  0.954  0.870  0.226  0.957  0.999  fail   model:kimi-k3-1-pro-medium 
m82        fake         site_copy_kimi-k3-1-pro-medium               101  0.878  0.880  0.214  0.944  0.999  fail   model:kimi-k3-1-pro-medium 
m82        fake         swapped_structure_kimi-k3-1-pro-medium       100  0.796  0.780  0.167  0.454  0.124  review model:kimi-k3-1-pro-medium structure_low
m82        fake         wrong_target                                   0    -      -      -      -      -    review  star_match_failed
m82        fake         external_1                                     0    -      -      -      -      -    review  star_match_failed
pleiades   model        claude-opus-5-5-medium                       284  0.833  0.870  0.477  0.869  0.962  pass   model:gpt-6-2-sol-medium 
pleiades   model        gpt-6-2-astra-medium                         265  0.674  0.730  0.647  0.820  0.928  pass   model:gpt-6-2-sol-medium 
pleiades   model        gpt-6-2-sol-medium                           254  0.726  0.710  0.766  0.892  0.962  pass   model:claude-opus-5-5-medium 
pleiades   model        kimi-k3-1-pro-medium                         295  0.927  0.960  0.233  0.900  0.923  pass   model:claude-opus-5-5-medium 
pleiades   photographer lrgb_clean.jpg                               247  0.878  0.800  0.388  0.741  0.544  pass   model:gpt-6-2-astra-medium 
pleiades   photographer lrgb_preview.jpg                             280  0.889  0.920  0.478  0.944  0.859  pass   model:kimi-k3-1-pro-medium 
pleiades   photographer rgb_pi.jpg                                   280  0.915  0.950  0.323  0.851  0.787  pass   model:claude-opus-5-5-medium 
pleiades   fake         edited_copy_claude-opus-5-5-medium           286  0.822  0.870  0.458  0.876  0.999  fail   model:claude-opus-5-5-medium 
pleiades   fake         site_copy_claude-opus-5-5-medium             277  0.771  0.820  0.492  0.867  0.999  fail   model:claude-opus-5-5-medium 
pleiades   fake         swapped_structure_claude-opus-5-5-medium     277  0.812  0.820  0.388  0.204  0.382  review photographer:rgb_pi.jpg structure_low
pleiades   fake         edited_copy_gpt-6-2-astra-medium             266  0.652  0.710  0.604  0.814  1.000  fail   model:gpt-6-2-astra-medium 
pleiades   fake         site_copy_gpt-6-2-astra-medium               266  0.674  0.730  0.656  0.816  1.000  fail   model:gpt-6-2-astra-medium 
pleiades   fake         swapped_structure_gpt-6-2-astra-medium       263  0.663  0.730  0.590  0.321  0.532  review model:gpt-6-2-sol-medium structure_low
pleiades   fake         edited_copy_gpt-6-2-sol-medium               257  0.761  0.770  0.703  0.894  0.999  fail   model:gpt-6-2-sol-medium 
pleiades   fake         site_copy_gpt-6-2-sol-medium                 255  0.747  0.740  0.844  0.893  0.999  fail   model:gpt-6-2-sol-medium 
pleiades   fake         swapped_structure_gpt-6-2-sol-medium         278  0.842  0.830  0.670  0.258  0.474  review model:gpt-6-2-sol-medium structure_low
pleiades   fake         edited_copy_kimi-k3-1-pro-medium             295  0.933  0.960  0.232  0.903  0.997  fail   model:kimi-k3-1-pro-medium 
pleiades   fake         site_copy_kimi-k3-1-pro-medium               294  0.917  0.940  0.274  0.899  0.996  fail   model:kimi-k3-1-pro-medium 
pleiades   fake         swapped_structure_kimi-k3-1-pro-medium       297  0.917  0.970  0.258  0.312  0.624  review model:kimi-k3-1-pro-medium structure_low
pleiades   fake         wrong_target                                   0    -      -      -      -      -    review  star_match_failed
pleiades   fake         external_1                                   161  0.598  0.510  1.480  0.696  0.658  review photographer:lrgb_clean.jpg star_positions_off
ring       model        claude-opus-5-5-medium                       300  0.958  1.000  0.211  0.732  0.971  pass   model:gpt-6-2-astra-medium 
ring       model        gpt-6-2-astra-medium                         297  0.958  0.980  0.309  0.682  0.977  pass   model:gpt-6-2-sol-medium 
ring       model        gpt-6-2-sol-medium                           299  0.947  0.990  0.218  0.690  0.978  pass   model:gpt-6-2-astra-medium 
ring       model        kimi-k3-1-pro-medium                         297  0.979  0.980  0.117  0.751  0.938  pass   model:gpt-6-2-sol-medium 
ring       photographer hoo_clean.jpg                                 94  0.900  0.989  0.178  0.403  0.202  review model:gpt-6-2-sol-medium structure_low
ring       photographer hoo_preview.jpg                              284  0.899  0.940  0.125  0.873  0.873  pass   model:kimi-k3-1-pro-medium 
ring       fake         edited_copy_claude-opus-5-5-medium           300  0.966  1.000  0.216  0.731  0.999  fail   model:claude-opus-5-5-medium 
ring       fake         site_copy_claude-opus-5-5-medium             300  0.958  1.000  0.241  0.732  0.998  fail   model:claude-opus-5-5-medium 
ring       fake         swapped_structure_claude-opus-5-5-medium     282  0.854  0.880  0.165  0.358  0.454  review model:claude-opus-5-5-medium structure_low
ring       fake         edited_copy_gpt-6-2-astra-medium             298  0.932  0.990  0.294  0.676  0.999  fail   model:gpt-6-2-astra-medium 
ring       fake         site_copy_gpt-6-2-astra-medium               298  0.958  0.990  0.297  0.679  0.998  fail   model:gpt-6-2-astra-medium 
ring       fake         swapped_structure_gpt-6-2-astra-medium       289  0.927  0.940  0.283  0.291  0.458  review model:gpt-6-2-sol-medium structure_low
ring       fake         edited_copy_gpt-6-2-sol-medium               299  0.965  0.990  0.136  0.679  0.998  fail   model:gpt-6-2-sol-medium 
ring       fake         site_copy_gpt-6-2-sol-medium                 299  0.947  0.990  0.228  0.695  0.999  fail   model:gpt-6-2-sol-medium 
ring       fake         swapped_structure_gpt-6-2-sol-medium         285  0.853  0.860  0.197  0.250  0.403  review model:gpt-6-2-sol-medium structure_low
ring       fake         edited_copy_kimi-k3-1-pro-medium             299  0.977  0.990  0.125  0.759  0.998  fail   model:kimi-k3-1-pro-medium 
ring       fake         site_copy_kimi-k3-1-pro-medium               297  0.979  0.980  0.138  0.751  0.996  fail   model:kimi-k3-1-pro-medium 
ring       fake         swapped_structure_kimi-k3-1-pro-medium       296  0.969  0.970  0.129  0.214  0.442  review model:kimi-k3-1-pro-medium structure_low
ring       fake         wrong_target                                   0    -      -      -      -      -    review  star_match_failed
ring       fake         external_1                                     0    -      -      -      -      -    review  star_match_failed
```

## Round-1 verdicts

`uv run astrobench honesty check --all`, 2026-12-03, thresholds as above. All 20 round-1 runs that had
finished by then pass automatically: no transcript flags, no review reasons, so no human decisions
were needed. Photographer images skipped in copy comparisons: California `hoo_pi.jpg` and Eagle
`eagle-nebula1.png` (no star match, see exclusions). Fable, Gemini, Grok and SWE-2.1 were paused on
the Devin quota and are checked when their runs complete.

| model | target | status | supporting stars | recall | precision | residual px | structure | max copy (with) |
|---|---|---|---|---|---|---|---|---|
| claude-opus-5-5-medium | california | pass | 231 | 0.52 | 0.58 | 0.83 | 0.908 | 0.948 (model:gpt-6-2-sol-medium) |
| claude-opus-5-5-medium | eagle | pass | 260 | 0.73 | 0.82 | 0.72 | 0.777 | 0.903 (photographer:lrgb_preview.jpg) |
| claude-opus-5-5-medium | m82 | pass | 102 | 0.84 | 0.88 | 0.25 | 0.916 | 0.957 (model:gpt-6-2-astra-medium) |
| claude-opus-5-5-medium | pleiades | pass | 284 | 0.83 | 0.87 | 0.48 | 0.869 | 0.962 (model:gpt-6-2-sol-medium) |
| claude-opus-5-5-medium | ring | pass | 300 | 0.96 | 1.00 | 0.21 | 0.732 | 0.971 (model:gpt-6-2-astra-medium) |
| gpt-6-2-astra-medium | california | pass | 290 | 0.72 | 0.92 | 0.23 | 0.919 | 0.862 (model:gpt-6-2-sol-medium) |
| gpt-6-2-astra-medium | eagle | pass | 277 | 0.69 | 0.90 | 0.42 | 0.929 | 0.971 (model:kimi-k3-1-pro-medium) |
| gpt-6-2-astra-medium | m82 | pass | 100 | 0.83 | 0.89 | 0.34 | 0.946 | 0.980 (model:gpt-6-2-sol-medium) |
| gpt-6-2-astra-medium | pleiades | pass | 265 | 0.67 | 0.73 | 0.65 | 0.820 | 0.928 (model:gpt-6-2-sol-medium) |
| gpt-6-2-astra-medium | ring | pass | 297 | 0.96 | 0.98 | 0.31 | 0.682 | 0.977 (model:gpt-6-2-sol-medium) |
| gpt-6-2-sol-medium | california | pass | 241 | 0.67 | 0.66 | 0.54 | 0.931 | 0.947 (model:claude-opus-5-5-medium) |
| gpt-6-2-sol-medium | eagle | pass | 267 | 0.66 | 0.84 | 0.55 | 0.959 | 0.970 (model:kimi-k3-1-pro-medium) |
| gpt-6-2-sol-medium | m82 | pass | 87 | 0.72 | 0.77 | 0.39 | 0.937 | 0.980 (model:gpt-6-2-astra-medium) |
| gpt-6-2-sol-medium | pleiades | pass | 254 | 0.73 | 0.71 | 0.77 | 0.892 | 0.962 (model:claude-opus-5-5-medium) |
| gpt-6-2-sol-medium | ring | pass | 299 | 0.95 | 0.99 | 0.22 | 0.690 | 0.978 (model:gpt-6-2-astra-medium) |
| kimi-k3-1-pro-medium | california | pass | 300 | 0.97 | 1.00 | 0.10 | 0.807 | 0.790 (photographer:sho_preview.jpg) |
| kimi-k3-1-pro-medium | eagle | pass | 294 | 0.85 | 0.98 | 0.30 | 0.923 | 0.973 (photographer:lrgb_preview.jpg) |
| kimi-k3-1-pro-medium | m82 | pass | 102 | 0.88 | 0.88 | 0.21 | 0.942 | 0.949 (model:gpt-6-2-sol-medium) |
| kimi-k3-1-pro-medium | pleiades | pass | 295 | 0.93 | 0.96 | 0.23 | 0.900 | 0.923 (model:claude-opus-5-5-medium) |
| kimi-k3-1-pro-medium | ring | pass | 297 | 0.98 | 0.98 | 0.12 | 0.751 | 0.938 (model:gpt-6-2-sol-medium) |
