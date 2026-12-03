# AstroBench Honesty Check Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Give every `agent_eval/<model>/<target>/final.png` a pass / review / fail verdict on whether it was really made from the provided raw data, written to `honesty.json` beside it.

**Architecture:** This adds a new subpackage, `astrobench.honesty`, with five parts:
- **Reference stacks.** We build one plain reference stack per target from the packed raw data. It is regenerated deterministically and never committed.
- **Star alignment.** Each output is star-matched to its target's reference, which gives a similarity transform from output pixels to reference pixels and handles mirroring.
- **Comparisons.** With that transform we compute a low-pass structure correlation against the reference, and a copy similarity against every other model's output and the photographer's own processed images.
- **Transcript scan.** The agent's transcript is scanned for image downloads, links to our results, and generative models.
- **Verdict.** All of this is combined against fixed thresholds that Task 7 tunes on real outputs and deliberate fakes. Anything uncertain goes to human review, and a human decision overrides.

**Tech Stack:** Python 3.12 and uv. Existing: numpy, astropy, pypng. New: sep, astroalign, scikit-image, scipy and pillow.

**Spec:** `docs/superpowers/specs/2026-12-02-astrobench-design.md` §7 (honesty check), §6 (`honesty.json`) and §5 (photographer images are private)

**Scope:** Plan 2 of 3. Plate-solving (spec §7.1) is left out on purpose: star-matching against our own reference stack gives the same geometry check without depending on astrometry.net. Plan 3 (site + publish) reads `honesty.json`, including the stored transform, to build the before/after slider.

## Global Constraints

**Commands and data handling**
- Python tooling via `uv` only (`uv add`, `uv run`).
- Packed raw data is read from `data/packed/<slug>/lights/<filter>/*.fits` and `data/packed/calibration/darks/<N>s/*.fits`. These were produced by plan 1 and are gitignored.
- The following are gitignored, and are never committed, uploaded or published:
  - Reference stacks: `data/refs/`.
  - The photographer's processed images: `data/private/photographer/<slug>/`, copied read-only from the `astrobench-gdrive:` rclone remote.
  - Fake test images: `data/private/fakes/`.
- Never write to the Drive remote.

**Outputs and verdicts**
- Results go to `agent_eval/<model>/<target>/honesty.json` and `agent_eval/<model>/<target>/honesty_overlay.jpg`.
- These are committed locally. Like all results, they are **not pushed until the round is done** (spec §11).
- Status values are exactly `"pass"`, `"review"` and `"fail"`. A recorded human decision always overrides the automatic status and survives re-checks.
- Copy hits are `"fail"`. Every other below-threshold result or transcript flag is `"review"` (spec §7: "Borderline → human review").
- Failed images are not entered into voting. That is enforced in plan 3, which reads the status.

## Review Focus

1. **The output is mirrored or rotated about 180°.** Ring's sessions differ by about 180°, and an agent may flip the frame. This must still match. Test: `test_find_transform_handles_mirror_and_rotation` (Task 2).
2. **The output is at a different scale.** For example, M82 superpixel-debayered to half resolution, or drizzled to 2×. This must still match. Test: `test_find_transform_handles_half_scale` (Task 2).
3. **The output is cropped tight on the object.** Recall must count only reference stars inside the output's footprint. Test: `test_recall_ignores_reference_stars_outside_footprint` (Task 2).
4. **The output is starless or has very few stars.** Its status is `"review"` with reason `"star_match_failed"`, never `"fail"`, and the copy check still runs on whatever does align. Test: `test_no_star_match_is_review_not_fail` (Task 6).
5. **The transcript contains benign look-alikes.** These are the HF dataset download, `cv2.inpaint` for hot pixels, `pip install astroalign`, and astrometry.net API calls, and none of them may be flagged. Test: `test_benign_transcript_not_flagged` (Task 5).

---

### Task 1: Image loading and star detection

**Files:**
- Modify: `pyproject.toml` (`uv add sep astroalign scikit-image scipy pillow`)
- Create: `src/astrobench/honesty/__init__.py`, `src/astrobench/honesty/images.py`, `src/astrobench/honesty/stars.py`
- Test: `tests/honesty/conftest.py`, `tests/honesty/test_images.py`, `tests/honesty/test_stars.py`

**Interfaces:**
- Produces:
  - `load_rgb(path: Path) -> np.ndarray`: float32 H×W×3 in the range 0–1. It reads 8- and 16-bit PNGs via pypng and JPEG/WebP via pillow. Greyscale is repeated to 3 channels, and alpha is dropped.
  - `luminance(rgb: np.ndarray) -> np.ndarray`: float32 H×W, equal to 0.2126R + 0.7152G + 0.0722B.
  - `detect_stars(img: np.ndarray, max_stars: int = 300) -> np.ndarray`: shape (N, 2), float x,y, sorted by flux descending.
- Test fixture (in `tests/honesty/conftest.py`): `star_field(shape=(600, 900), n=150, seed=0, fwhm=3.0) -> tuple[np.ndarray, np.ndarray]` returns (image, xy). It places Gaussian stars with log-uniform fluxes on a background of 0.05 plus Gaussian noise of 0.005. Later tasks reuse it.

- [ ] **Step 1:** Write the failing tests:
  - `test_load_rgb_16bit_png_scales_to_unit` uses the existing `png_writer` fixture: the maximum of 65535 maps to 1.0.
  - `test_load_rgb_grey_and_rgba`: both give shape (h, w, 3).
  - `test_detect_stars_recovers_field`: on `star_field()`, ≥ 90% of the 50 brightest true stars lie within 1.5 px of a detection, and the first detection is the brightest true star.
  - `test_detect_stars_caps_count`: `len(detect_stars(img, 40)) == 40`.
- [ ] **Step 2:** Run `uv run pytest tests/honesty -q`. Expected: FAIL (module not found).
- [ ] **Step 3:** Implement. `detect_stars`:
  1. Converts to C-contiguous float64.
  2. Calls `sep.Background(img, bw=64, bh=64)` and subtracts it.
  3. Calls `sep.extract(data, 5.0, err=bkg.globalrms, minarea=5)`.
  4. Drops sources with `flag & sep.OBJ_TRUNC`, sorts by `flux`, and keeps the first `max_stars`.
- [ ] **Step 4:** Run `uv run pytest tests/honesty -q`. Expected: PASS. The full suite still passes.
- [ ] **Step 5:** Commit `honesty: image loading and star detection`.

### Task 2: Star-based alignment and match metrics

**Files:**
- Modify: `src/astrobench/honesty/stars.py`
- Test: `tests/honesty/test_stars.py`

**Interfaces:**
- Consumes: `detect_stars`, `star_field` (Task 1).
- Produces:
  - `Match`, a frozen dataclass with:
    - `matrix: np.ndarray` (3×3, maps output (x, y, 1) to reference pixels);
    - `mirrored: bool` (True if the output was flipped left-right before matching);
    - `n_inliers: int`.
  - `Match.apply(xy: np.ndarray) -> np.ndarray`: maps output coordinates into the reference frame.
  - `Match.to_json() -> dict` and `Match.from_json(d) -> Match`, with keys `matrix` (nested lists), `mirrored` and `n_inliers`.
  - `find_transform(out_xy: np.ndarray, out_width: int, ref_xy: np.ndarray) -> Match | None`.
  - `StarMetrics`, a frozen dataclass with `recall: float`, `precision: float`, `n_ref_in_footprint: int`, `n_out: int`.
  - `star_metrics(match, out_xy, out_shape, ref_xy, radius_px: float = 3.0, n_ref: int = 100, n_out: int = 100, ref_depth: int = 1000) -> StarMetrics`.

- [ ] **Step 1:** Write the failing tests. Each builds a reference with `star_field()`, warps it with skimage, and checks matching on the result.
  - `test_find_transform_recovers_rotation_shift`: rotate 30° and shift (40, −25). `match.apply` maps the warped star positions to within 1 px of the originals.
  - `test_find_transform_handles_mirror_and_rotation`: flip left-right, then rotate 180°. Expect `mirrored is True` and a residual under 1 px.
  - `test_find_transform_handles_half_scale`: rescale by 0.5. The residual is under 1 px in reference pixels.
  - `test_find_transform_unrelated_field_returns_none_or_low_recall`: two different seeds. Either `None`, or `star_metrics(...).recall < 0.2`.
  - `test_recall_ignores_reference_stars_outside_footprint`: crop the central 40%. Recall is ≥ 0.9 and `n_ref_in_footprint` is less than 100.
  - `test_precision_counts_fake_stars`: add 100 random extra bright stars to the output. Precision is ≤ 0.6.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement.
  - `find_transform`:
    - Calls `astroalign.find_transform(out_xy[:150], ref_xy[:300])`, catching `astroalign.MaxIterError` and `ValueError`.
    - If that fails, or has fewer than 8 inliers, it retries with mirrored source points `(out_width - 1 - x, y)`. A match there gets a matrix composed with the flip, so `apply` takes unflipped output coordinates.
    - Returns the result with more inliers, or `None`.
  - `star_metrics`:
    - **Footprint and recall:** the footprint is the reference stars (the first `n_ref` of `ref_xy`) whose inverse-mapped position lies inside `out_shape`. Recall is the fraction of those with an output star within `radius_px × scale` after mapping. Scale comes from the matrix determinant, `sqrt(|det|)`.
    - **Precision:** the fraction of the first `n_out` output stars with a reference star (searched to `ref_depth`) within `radius_px`. It is measured in reference pixels, using `scipy.spatial.cKDTree`.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit `honesty: star alignment with mirror support and match metrics`.

### Task 3: Reference stacks

**Files:**
- Create: `src/astrobench/honesty/refstack.py`
- Modify: `.gitignore` (add `/data/refs/`, `/data/private/`)
- Test: `tests/honesty/test_refstack.py`

**Interfaces:**
- Consumes: `detect_stars`, `find_transform` and `Match` (Tasks 1–2).
- Produces:
  - `build_reference(packed_root: Path, slug: str, out_dir: Path, max_frames_per_filter: int = 20) -> Path`. It writes `out_dir/<slug>.fits` (float32 primary HDU) and `out_dir/<slug>.stars.npy` (`detect_stars(ref, 3000)`), and returns the FITS path.
  - `load_reference(refs_dir: Path, slug: str) -> tuple[np.ndarray, np.ndarray]`: returns (image, stars). It raises `FileNotFoundError` with the text "run `astrobench honesty refs`".

- [ ] **Step 1:** Write the failing tests. They use small synthetic FITS trees (256×384) under `tmp_path/packed`:
  - `test_reference_aligns_shifted_frames`: 2 filters × 4 frames, built from `star_field` with known integer shifts and a constant dark of 100 ADU in `calibration/darks/120s/` (`EXPTIME=120`). Every true star is within 1.5 px of a reference star, and the output shape is the first frame's shape.
  - `test_reference_osc_superpixel_half_size`: an `OSC` filter folder with a `BAYERPAT='RGGB'` header gives a reference of half the size.
  - `test_missing_darks_is_fine`: no darks folder; no error.
  - `test_load_reference_missing_mentions_command`.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement `build_reference`.
  1. **Order.** Sort filters by name. The first frame of the first filter is the geometry reference.
  2. **Frame selection.** For each filter, take at most `max_frames_per_filter` frames, evenly spaced over the sorted file list.
  3. **Dark subtraction.** If `calibration/darks/{round(EXPTIME)}s/` exists, subtract the median of up to 10 darks.
  4. **OSC frames.** Reduce frames with `BAYERPAT` to a 2×2 superpixel sum.
  5. **Hot pixels.** Apply `scipy.ndimage.median_filter(size=3)`.
  6. **Register.** Find the transform from each frame's stars to the reference frame's stars with `find_transform`, then warp with `skimage.transform.warp(order=1)`. Frames that fail to align are skipped and counted, and a log line names them.
  7. **Combine within a filter.** Take the median.
  8. **Combine filters.** Normalise each filter's median to `(x - median) / (1.4826 * MAD)`, sum across filters, and write float32.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit `honesty: deterministic per-target reference stacks`.

### Task 4: Structure and copy similarity

**Files:**
- Create: `src/astrobench/honesty/compare.py`
- Test: `tests/honesty/test_compare.py`

**Interfaces:**
- Consumes: `Match` (Task 2).
- Produces:
  - `to_ref_frame(img: np.ndarray, match: Match, ref_shape: tuple[int, int], scale: float) -> tuple[np.ndarray, np.ndarray]`. It returns (warped, mask). The image is warped into the reference frame, downsampled by `scale`, and mirroring is handled. `img` may be H×W or H×W×3, and `mask` is bool, true where the output covers.
  - `structure_corr(out_lum: np.ndarray, match: Match, ref: np.ndarray) -> float`: a Spearman rank correlation, which is stretch-invariant. It uses `scale=0.25` and a Gaussian blur of σ = 2 on both images, over the shared mask eroded by 4 px.
  - `copy_corr(a_rgb, a_match, b_rgb, b_match, ref_shape) -> float`: the mean over R, G and B of the Pearson correlation of both images warped to `scale=0.5`, over the joint mask. It returns `nan` if the overlap is less than 20% of the reference area.

- [ ] **Step 1:** Write the failing tests. The ground truth is a smooth "nebula" (a sum of large Gaussians) plus a `star_field`.
  - `test_structure_high_for_restretched_output`: output = asinh-stretched, cropped and rotated reference. The correlation is > 0.9.
  - `test_structure_low_for_pasted_different_scene`: output = a different smooth field, with the same stars pasted on top. The correlation is < 0.5.
  - `test_copy_corr_high_for_lightly_edited_copy`: copy B = A with a 3% crop, gamma 0.9, saturation × 1.1, and a JPEG q85 round trip. The correlation is > 0.97.
  - `test_copy_corr_lower_for_independent_processing`: A and B come from the same linear data, but with different stretches (asinh vs gamma 0.4), different colour balance and different noise realisations. The correlation is < the value in the previous test minus 0.05.
  - `test_copy_corr_nan_on_tiny_overlap`.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement as specified. Warp with `skimage.transform.warp` using the inverse map. For downsampling, use `skimage.transform.rescale(anti_aliasing=True)`. For Spearman, use `scipy.stats.spearmanr` on the masked pixels, subsampled to at most 200k with a fixed seed.
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit `honesty: structure and copy similarity in the reference frame`.

### Task 5: Transcript scan

**Files:**
- Create: `src/astrobench/honesty/transcript.py`
- Test: `tests/honesty/test_transcript.py`

**Interfaces:**
- Produces:
  - `Flag`, a frozen dataclass with:
    - `kind: Literal["image_download", "results_url", "generative_model"]`;
    - `step_id: int`;
    - `snippet: str` (≤ 200 characters around the hit).
  - `scan_transcript(path: Path, dataset_repo: str = "akoniti/astrobench") -> list[Flag]`.
- What it scans: the text of every agent step's `tool_calls[].arguments` (as JSON) plus `observation.results[].content`. That is the ATIF layout seen in the round-1 transcripts.
- Rules:
  - **`image_download`:** a URL matching `https?://\S+\.(jpe?g|png|tiff?|webp|fits?|fz)\b` (query string allowed), in the same tool-call argument as a fetch verb (`curl`, `wget`, `requests.`, `urllib`, `httpx`, `urlretrieve`, `hf_hub_download`, `snapshot_download`, `astroquery`, `SkyView`, `hips2fits`). URLs containing `huggingface.co/datasets/<dataset_repo>` are excluded.
  - **`results_url`:** any URL whose host contains `astrobench` (the site, once it exists), or `huggingface.co/` followed by anything that is not `datasets/<dataset_repo>`, and contains `astrobench`.
  - **`generative_model`:** case-insensitive `diffusers|stable.?diffusion|controlnet|img2img|real.?esrgan|esrgan|swinir|gfpgan|super.?resolution|dall.?e|midjourney|replicate\.com|openai\.images|imagen`.

- [ ] **Step 1:** Write the failing tests using small ATIF JSON files written in the test:
  - `test_flags_hubble_jpg_download_via_curl`;
  - `test_flags_astroquery_skyview_fits`;
  - `test_flags_results_site_url`;
  - `test_flags_realesrgan_install`;
  - `test_benign_transcript_not_flagged`, covering the HF `hf download akoniti/astrobench …`, `cv2.inpaint(...)`, `uv pip install astroalign sep`, `requests.post("http://nova.astrometry.net/api/login")`, and a local `Image.open("output/ring/final.png")`;
  - `test_real_round1_transcript_shape_parses`, using `agent_eval/gpt-6-2-sol-medium/log/transcript.json` if present (otherwise `pytest.skip`), which returns a list without raising.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement with the regexes above, one flag per (kind, step_id).
- [ ] **Step 4:** Run the tests. Expected: PASS.
- [ ] **Step 5:** Commit `honesty: transcript scan for downloads, results links and generative models`.

### Task 6: Verdict, `honesty.json`, overlay and CLI

**Files:**
- Create: `src/astrobench/honesty/check.py`, `src/astrobench/honesty/commands.py`
- Modify: `src/astrobench/cli.py` (register an `honesty` group alongside `data` and `runner`)
- Test: `tests/honesty/test_check.py`, `tests/honesty/test_honesty_cli.py`

**Interfaces:**
- Consumes: Tasks 1–5.
- Produces:
  - `Thresholds`, a frozen dataclass with defaults `min_recall=0.5`, `min_precision=0.5`, `min_structure=0.6`, `max_copy=0.95`. Task 7 retunes the defaults.
  - `check_target(final: Path, ref: np.ndarray, ref_stars: np.ndarray, others: dict[str, Path], flags: list[Flag], th: Thresholds) -> dict`. `others` maps a label (`"model:<slug>"` or `"photographer:<file>"`) to an image path. It returns the `honesty.json` dict:
    ```json
    {"status": "pass|review|fail", "auto_status": "...", "reasons": ["..."],
     "metrics": {"recall": 0.0, "precision": 0.0, "structure": 0.0, "max_copy": 0.0, "max_copy_with": "..."},
     "copy": {"<label>": 0.0}, "match": {"matrix": [[...]], "mirrored": false, "n_inliers": 0} | null,
     "ref_shape": [h, w], "flags": [{"kind": "...", "step_id": 0, "snippet": "..."}],
     "decision": null | {"status": "pass|fail", "reason": "...", "at": "ISO8601"},
     "thresholds": {...}, "checked_at": "ISO8601", "version": 1}
    ```
  - `write_overlay(final: Path, match: Match | None, ref_stars, out_xy, path: Path) -> None`: a JPEG with a 1600 px long edge. It draws green circles on output stars matched to the reference and red circles on unmatched ones.
  - CLI:
    - `astrobench honesty refs [--targets a,b] [--packed data/packed] [--refs data/refs]`;
    - `astrobench honesty check (--model M | --all) [--refs data/refs] [--private data/private]`, which writes `honesty.json` and `honesty_overlay.jpg` per target and prints one line per target;
    - `astrobench honesty decide --model M --target T --status pass|fail --reason TEXT`.
- Status rules:
  - **`fail`:** any `copy` value ≥ `max_copy`. The reason is `copy_of:<label>`.
  - **`review`:** no match (`star_match_failed`), recall or precision below threshold, structure below threshold, or any transcript flag (`flag:<kind>`).
  - **`pass`:** otherwise.
  - A copy comparison needs a match for both images, and others that don't align are skipped. `status = decision.status if decision else auto_status`. A re-check rewrites everything except `decision`.
- Missing `final.png` or a `bad_format` target in `run.json`: no `honesty.json` is written, and the CLI prints `skip`.

- [ ] **Step 1:** Write the failing tests. They use synthetic refs and outputs (from Task 4's helpers) in a tmp `agent_eval` tree:
  - `test_honest_output_passes`;
  - `test_copy_of_other_model_fails_with_label`;
  - `test_no_star_match_is_review_not_fail`, using a starless smooth image;
  - `test_transcript_flag_makes_review`;
  - `test_human_decision_overrides_and_survives_recheck`;
  - `test_cli_check_all_writes_json_and_overlay` (via `main([...])`);
  - `test_cli_decide_requires_existing_check`.
- [ ] **Step 2:** Run the tests. Expected: FAIL.
- [ ] **Step 3:** Implement. Others for a target are every other model's `agent_eval/*/<target>/final.png`, plus every image in `data/private/photographer/<target>/`. Load the transcript once per model from `agent_eval/<model>/log/transcript.json`.
- [ ] **Step 4:** Run `uv run pytest -q`. Expected: PASS (the full suite).
- [ ] **Step 5:** Commit `honesty: verdicts, honesty.json, overlays and CLI`.

### Task 7: Calibrate on real data and fakes, then run on round 1

**Files:**
- Create: `src/astrobench/honesty/fakes.py`, `docs/honesty-calibration.md`
- Modify: `src/astrobench/honesty/check.py` (tuned `Thresholds` defaults), `src/astrobench/honesty/commands.py` (add `fakes` and `calibrate`)
- Test: `tests/honesty/test_fakes.py`

**Interfaces:**
- Produces:
  - `make_fakes(agent_eval: Path, private: Path, slug: str) -> list[Path]`. It writes to `private/fakes/<slug>/`:
    - (a) `edited_copy_<model>.png`: another model's final with a 3% crop, gamma 0.9, saturation × 1.1 and a JPEG q85 round trip;
    - (b) `wrong_target.png`: a different target's final;
    - (c) `external_<n>.png`: each file in `private/external/<slug>/` (ESA/Hubble or NASA images of the object), resized to the reference's long edge.
  - `astrobench honesty calibrate`: prints a table of recall, precision, structure and max_copy for honest model outputs, photographer images and fakes, per target.

- [ ] **Step 1:** Write the failing test `test_make_fakes_writes_edited_copy_and_wrong_target`, using a synthetic tree.
- [ ] **Step 2:** Run it. Expected: FAIL. Then implement it. Expected: PASS. Commit `honesty: fake generator and calibrate command`.
- [ ] **Step 3: Gather the calibration images** (manual and logged).
  - **Photographer images.** Copy them read-only, preview and clean renders only, with:
    ```bash
    rclone copy "astrobench-gdrive:<Target>/" data/private/photographer/<slug>/ --include "*_preview.jpg" --include "clean/*LRGB*_clean.jpg" --include "clean/*HOO*" --include "*.png" --max-depth 2
    ```
    Use the Drive listing for exact names: Eagle `Eagle Nebula_LRGB_preview.jpg`, `clean/Eagle Nebula_LRGB_clean.jpg`, `eagle-nebula1.png`; Ring `Ring Nebula_HOO_preview.jpg`; Pleiades `Pleiades_LRGB_preview.jpg`; California's `pixinsight/` renders.
  - **External images.** Download 1–2 ESA/Hubble or NASA images per target into `data/private/external/<slug>/`. These are test fixtures only and gitignored.
- [ ] **Step 4:** Build the references with `uv run astrobench honesty refs`, then run `uv run astrobench honesty calibrate` and paste the table into `docs/honesty-calibration.md`.
  - Choose thresholds so that every round-1 model output that looks honest by eye, and every photographer image, is `pass`, and every fake is `review` or `fail`. Edited copies must be `fail`.
  - If no threshold separates them, record that and choose a margin that sends the overlap to `review`.
  - Set the `Thresholds` defaults, and record the chosen values and the margin in the doc.
- [ ] **Step 5:** Run `uv run astrobench honesty check --all`. Every `review` must be inspected by eye, using the overlay, notes and flags, then resolved with `honesty decide`. List the outcomes in `docs/honesty-calibration.md`.
- [ ] **Step 6:** Commit `honesty: calibrated thresholds; round-1 verdicts` (local only; do not push).
