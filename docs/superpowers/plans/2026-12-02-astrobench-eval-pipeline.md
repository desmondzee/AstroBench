# AstroBench Eval Pipeline (Data + Devin Runner) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Package the 5 benchmark targets' raw data onto Hugging Face and run any model, via Devin CLI in an isolated Docker container on a subscription login, from `instruction.md` to collected results in `agent_eval/<model>/`.

**Architecture:** A uv-managed Python package `astrobench` with two halves. `astrobench.data` copies raw FITS from a local mirror of the Drive folder into a clean dataset layout, reports FITS headers, and publishes to HF. `astrobench.runner` creates a fresh workspace outside the repo, starts a long-lived container (Devin CLI + Python/uv, creds volume), drives Devin headlessly with a resume/nudge loop and active-time accounting, then collects outputs and writes `run.json`. Docker/Devin are behind an `Executor` protocol so the loop is unit-tested with a fake.

**Tech Stack:** Python 3.12, uv, pytest, astropy, numpy, pypng, huggingface_hub; Docker; Devin CLI (`curl -fsSL https://cli.devin.ai/install.sh | bash`).

**Spec:** `docs/superpowers/specs/2026-12-02-astrobench-design.md`

**Scope:** This is plan 1 of 3. Plan 2 = honesty check (spec §7). Plan 3 = website + publish pipeline (spec §8–9). Both are written after this plan's Task 1 confirms Devin CLI can view images.

## Global Constraints

- Python tooling via `uv` only (`uv add`, `uv run`); never pip/venv directly. Node tooling (plan 3) via pnpm.
- Code licence MIT (existing `LICENSE`); dataset licence **CC-BY-4.0**, photographer credited in the dataset card; no watermark.
- The HF dataset **must not contain** processed images, stacks, masters or pipeline reports — only raw `.fit`/`.fits` light, flat, dark and bias frames plus `README.md` and `manifest.json`.
- Targets (exact slugs): `california` (night 1 only, 2026-11-20), `eagle`, `pleiades`, `m82`, `ring`.
- Harness: Devin CLI for every model; no custom tools, system prompts or MCP servers; highest reasoning setting the CLI exposes per model.
- Agents get only `instruction.md` + `data.md` in an otherwise empty workspace; the repo is never mounted into a container.
- Deliverable per target: `output/<slug>/final.png` (16-bit RGB PNG), `output/<slug>/notes.md`, `output/<slug>/intermediates/`.
- Safety cap: **10 h active time** (36000 s) per model run; rate-limit pauses are not active time.
- Same fixed nudge text for every model; nudge count recorded. One clean re-run for infrastructure failures only.
- v1 runs are sequential (one container at a time — shared creds volume). Container limits: 8 vCPU, 16 GB RAM, no GPU.
- Workspaces live under `~/astrobench-runs/` (outside the repo).

## Review Focus

1. **Agent writes the image in the wrong format** (8-bit, RGBA, greyscale) → still counts as submitted, flagged `bad_format` with the reason, never silently dropped. Test: `test_check_outputs_flags_8bit_as_bad_format` (Task 5).
2. **Agent writes to a near-miss path** (`output/California/final.png`, `final.PNG`) → that target reports `missing`, and the nudge names the exact expected paths. Test: `test_nudge_lists_exact_missing_paths` (Task 5).
3. **Login expires or Devin can't authenticate mid-run** → classified as infrastructure failure, not a model DNF; the CLI re-runs once in a fresh workspace. Tests: `test_auth_error_returns_infra_error`, `test_cli_retries_infra_error_once` (Tasks 7, 8).
4. **Same-named raw files from different sessions** ("(1)"/"(2)" restarts, bare `0000.fits`) → nothing is overwritten; identical bytes are de-duplicated, different bytes both kept. Tests: `test_pack_keeps_both_on_name_collision`, `test_pack_dedupes_identical_files` (Task 2).
5. **Disk fills up** (~11 GB data per workspace, runs accumulate) → runner refuses to start below 50 GB free with a clear message. Test: `test_check_free_space_raises` (Task 5).

---

### Task 1: Devin CLI spike — container, login, headless, image viewing (GATE)

Exploratory; produces files, not unit tests. **If image viewing fails for the models we care about, stop after Step 6 and report to the user — the design depends on it.**

**Files:**
- Create: `agent_eval/runner/Dockerfile`
- Create: `agent_eval/runner/login.md`
- Create: `docs/superpowers/notes/2026-12-02-devin-cli-spike.md`
- Create: `agent_eval/models.snapshot.json`

**Interfaces:**
- Produces (recorded in the spike notes, consumed by Tasks 6–8): docker image tag `astrobench-devin:latest`; in-container user `agent`, home `/home/agent`, workspace mount `/workspace`; **creds directory path** inside the container (mounted from Docker volume `astrobench-devin-creds`); exact headless flags; how resume works under `-p` (`-c` vs `-r <id>`, where the session id comes from); effort/reasoning flag (if any); `--export` file format and where token/credit usage appears in it; stdout/stderr/exit code for auth failure and for credit/rate-limit exhaustion (or "not observed").

- [ ] **Step 1:** Start Docker Desktop (`open -a Docker`), confirm `docker info` succeeds.
- [ ] **Step 2:** Write `agent_eval/runner/Dockerfile`: `debian:bookworm-slim` + `curl ca-certificates git python3 python3-venv procps`, uv (official installer), non-root user `agent`, Devin CLI via `curl -fsSL https://cli.devin.ai/install.sh | bash` as `agent`, `WORKDIR /workspace`, `CMD ["sleep","infinity"]`. Build: `docker build -t astrobench-devin:latest agent_eval/runner`. Expected: `docker run --rm astrobench-devin:latest devin --version` prints a version.
- [ ] **Step 3:** Login (user present — needs their browser): `docker volume create astrobench-devin-creds`; run the container interactively with the volume mounted at a candidate path (try `/home/agent/.config/devin`; find the real path with `find /home/agent -newer /tmp/marker` after login) and run `devin auth login --force-manual-token-flow`. Remount the volume in a **new** container and confirm `devin auth status` is logged in. Write the exact steps to `agent_eval/runner/login.md`.
- [ ] **Step 4:** `devin models list --format json > agent_eval/models.snapshot.json` (inside container, copied out). Record `devin --help` effort/reasoning options in the notes.
- [ ] **Step 5:** Headless run in a scratch workspace: `devin --model swe-1-6-fast --permission-mode dangerous --respect-workspace-trust false --export /workspace/log.json -p "Create hello.py that prints 42 and run it."` Expected: `hello.py` exists, `log.json` exists. Record the export's structure (top-level keys, where tokens/credits live).
- [ ] **Step 6 (gate):** Generate `test.png` (left half solid red, right half solid blue, a white "7" in the centre) with a one-off `uv run --with pillow` script, copy into a scratch workspace, then for **at least** the Cognition model and one Anthropic model: `devin --model <m> ... -p "Open test.png and describe exactly what you see, including any digit."` Pass = correct colours and digit. Record per-model result in the notes. On fail: stop and report.
- [ ] **Step 7:** Resume: after Step 5, run a second `-p` call with `-c` (and, if needed, `-r <id>`) asking "What file did you create?" Record which form continues the prior session under `-p`, and that the session survives across `docker exec` calls in the same container.
- [ ] **Step 8:** Record failure signatures: run with the creds volume **not** mounted → note exit code + stderr (auth failure). Note credit/rate-limit signature if documented or observed; else "not observed — treat non-zero exit with stderr matching /limit|quota|credit/i as rate-limited".
- [ ] **Step 9: Commit** — `git add agent_eval/runner docs/superpowers/notes agent_eval/models.snapshot.json && git commit -m "spike: Devin CLI in Docker (login, headless, images, resume)"`

---

### Task 2: Python scaffold, targets config, dataset packer

**Files:**
- Create: `pyproject.toml` (uv project `astrobench`, src layout, `[project.scripts] astrobench = "astrobench.cli:main"`, deps astropy numpy pypng huggingface_hub, dev dep pytest)
- Create: `src/astrobench/__init__.py`, `src/astrobench/targets.py`, `src/astrobench/data/__init__.py`, `src/astrobench/data/pack.py`
- Create: `data/targets.toml` (structure now; real paths in Task 3)
- Test: `tests/conftest.py` (fixture `make_fits(path, exptime=120.0, gain=300, offset=20, temp=0.0, filt="L", shape=(8, 12), seed=0)` writing a tiny FITS with those header keys: `EXPTIME GAIN OFFSET CCD-TEMP FILTER`), `tests/data/test_pack.py`, `tests/test_targets.py`

**Interfaces:**
- Produces:
  - `Target(slug: str, name: str, lights: dict[str, list[str]], flats: dict[str, list[str]], exclude: tuple[str, ...])` — dicts map filter → source dirs relative to the mirror root (TOML accepts a string or a list of strings; a string is normalised to a one-element list).
  - `Calibration(darks: dict[str, str], bias: str)` — darks maps exposure label (`"120s"`) → source dir.
  - `load_targets(path: Path) -> tuple[list[Target], Calibration]` in `astrobench/targets.py`.
  - `PackedFile(dest: str, source: str, sha256: str, size: int)`; `pack_dataset(source_root: Path, dest_root: Path, targets: list[Target], calib: Calibration) -> list[PackedFile]` in `astrobench/data/pack.py`; writes `dest_root/manifest.json` (list of PackedFile dicts, dest paths relative to dest_root).
- Dataset layout produced: `<slug>/lights/<filter>/<file>`, `<slug>/flats/<filter>/<file>`, `calibration/darks/<label>/<file>`, `calibration/bias/<file>`.

`data/targets.toml` shape:
```toml
[[target]]
slug = "eagle"
name = "Eagle Nebula (M16)"
exclude = []
[target.lights]
L = "Eagle Nebula/subs/2025-06-27/L"
[target.flats]

[calibration]
bias = "Calibration/Bias"
[calibration.darks]
"120s" = "Calibration/Darks/120"
```

- [ ] **Step 1: Write failing tests**

```python
# tests/test_targets.py
def test_load_targets_parses_targets_and_calibration(tmp_path):  # write the toml above
    targets, calib = load_targets(p)
    assert targets[0].slug == "eagle" and targets[0].lights == {"L": ["Eagle Nebula/subs/2025-06-27/L"]}
    assert targets[0].flats == {} and calib.darks == {"120s": "Calibration/Darks/120"}

def test_load_targets_rejects_duplicate_slugs(tmp_path):
    with pytest.raises(ValueError, match="duplicate slug"): load_targets(p)

# tests/data/test_pack.py
def test_pack_copies_lights_flats_darks_bias_into_layout(tmp_path, make_fits):
    files = pack_dataset(src, dst, targets, calib)
    assert (dst / "eagle/lights/L/a.fits").exists()
    assert (dst / "calibration/darks/120s/d.fits").exists()
    assert (dst / "calibration/bias/b.fits").exists()
    assert json.loads((dst / "manifest.json").read_text())[0].keys() == {"dest", "source", "sha256", "size"}

def test_pack_only_copies_fits(tmp_path, make_fits):  # source dir also holds x.png, y.jpg, z.xisf, s.tif
    pack_dataset(...)
    assert sorted(p.suffix for p in (dst / "eagle/lights/L").iterdir()) == [".fits"]

def test_pack_skips_zero_byte_and_excluded(tmp_path, make_fits):  # empty _0030.fit; exclude=("*(2).fits",)
    assert not (dst / "eagle/lights/L/_0030.fit").exists()
    assert not (dst / "eagle/lights/L/0000 (2).fits").exists()

def test_pack_keeps_both_on_name_collision(tmp_path, make_fits):  # L = ["dirA", "dirB"], both hold a different 0000.fits
    assert sorted(p.name for p in (dst / "eagle/lights/L").iterdir()) == ["0000.fits", "0000__1.fits"]

def test_pack_dedupes_identical_files(tmp_path, make_fits):  # same bytes, same name, two source dirs
    assert [p.name for p in (dst / "eagle/lights/L").iterdir()] == ["0000.fits"]
```

- [ ] **Step 2:** `uv run pytest tests -q` → FAIL (module not found).
- [ ] **Step 3:** Implement `load_targets` (stdlib `tomllib`) and `pack_dataset`. Copy rules: extensions `.fit`/`.fits` (case-insensitive) only, non-recursive per source dir, skip size 0, skip `fnmatch` against `exclude`; on dest-name collision compare sha256 — equal → skip, different → `<stem>__<n><suffix>` with the lowest free n ≥ 1. Use `shutil.copy2`.
- [ ] **Step 4:** `uv run pytest tests -q` → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(data): targets config and raw dataset packer"`

---

### Task 3: FITS header report, real target mapping, pack the dataset

**Files:**
- Create: `src/astrobench/data/headers.py`, `src/astrobench/cli.py` (argparse; subcommands `data pack`, `data headers`)
- Modify: `data/targets.toml` (real paths for all 5 targets + calibration library)
- Create: `docs/data/header-report.md` (generated; **not** uploaded to HF)
- Test: `tests/data/test_headers.py`

**Interfaces:**
- Consumes: `load_targets`, `pack_dataset` (Task 2).
- Produces: `GroupSummary(group: str, count: int, exptimes: set[float], gains: set, offsets: set, temp_range: tuple[float, float] | None, shapes: set[tuple[int, int]], filters: set[str])`; `summarize_group(group: str, paths: list[Path]) -> GroupSummary`; `dark_warnings(light: GroupSummary, darks: list[GroupSummary]) -> list[str]`; `header_report(dataset_root: Path) -> str` (markdown). Header keys read with fallbacks: exposure `EXPTIME|EXPOSURE`, temp `CCD-TEMP|SET-TEMP`, filter `FILTER`.
- CLI: `uv run astrobench data pack --source <mirror_root> --dest <dir> [--config data/targets.toml]`; `uv run astrobench data headers <dataset_dir> > docs/data/header-report.md`.

- [ ] **Step 1: Write failing tests**

```python
def test_summarize_group_collects_header_sets(make_fits, tmp_path):
    s = summarize_group("eagle/lights/L", [f1_120s_g300, f2_120s_g300])
    assert s.count == 2 and s.exptimes == {120.0} and s.gains == {300} and s.shapes == {(8, 12)}

def test_summarize_group_reads_exposure_fallback_key(make_fits, tmp_path):  # file has EXPOSURE not EXPTIME
    assert summarize_group("g", [f]).exptimes == {180.0}

def test_dark_warnings_none_when_matching():
    assert dark_warnings(light(120, 300, 20, (8, 12)), [dark(120, 300, 20, (8, 12))]) == []

def test_dark_warnings_reports_missing_exposure_and_gain_mismatch():
    w = dark_warnings(light(5, 300, 20, (8, 12)), [dark(30, 300, 20, (8, 12))])
    assert any("no dark with exposure 5" in x for x in w)
    w = dark_warnings(light(120, 120, 20, (8, 12)), [dark(120, 300, 20, (8, 12))])
    assert any("gain" in x for x in w)
```
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement `headers.py` and the two CLI subcommands. **Step 4:** Run → PASS. Commit `feat(data): FITS header report and data CLI`.
- [ ] **Step 5 (needs user):** Make the Drive folder available locally — in Google Drive (web), "Add shortcut to My Drive" on the `Astrophotog` folder, then let Google Drive for Desktop sync it (or `brew install rclone` + `rclone config` a Drive remote and `rclone copy`). Mirror root = the local `Astrophotog` folder.
- [ ] **Step 6:** Fill `data/targets.toml` by inspecting the mirror. Known facts (spec §10 + Drive survey): California = night **2026-11-20 only**, filters H/O/S, flats H and O from that night (no S flat); Eagle = `Eagle Nebula/subs/2025-06-27/{L,R,G,B}` (do **not** include the misfiled Eagle L frames under Lagoon), no flats; Pleiades = L/R/G/B 5 s, add `exclude = ["*(2).fits"]` only if those files differ in name only (dedupe handles identical bytes); M82 = `16 INCH/M82` colour frames (the 0-byte `_0030.fit` is skipped automatically), **no flats** (the `Flat (294)` set is at a different rotator angle — never include); Ring = `Ring Nebula` H/O subs (raw only — not `process/` or `pp_` files); calibration = raw darks per exposure (30/60/90/120/180/300 s) and raw bias. Never point at `process/`, `clean/`, `pixinsight/`, `masters/`, `jpeg/` or `_duplicates/`.
- [ ] **Step 7:** `uv run astrobench data pack --source "<mirror>" --dest ~/astrobench-data/v1`. Expected: per-target lights counts ≈ survey (Eagle L20 R10 G11 B20; Ring H32 O30; Pleiades L~58 R50 G56 B60; M82 25; California night-1 H/O/S), darks 120, bias 50. Then `uv run astrobench data headers ~/astrobench-data/v1 > docs/data/header-report.md`; read it. Any gain/offset/temperature mismatch between lights and darks for the mono targets → **report to the user before publishing** (it changes what we ship). M82 is expected to mismatch the library (different camera) — that's fine.
- [ ] **Step 8: Commit** — `git add data/targets.toml docs/data/header-report.md && git commit -m "data: real target mapping and header report"`

---

### Task 4: Publish to Hugging Face, dataset card, `data.md`

**Files:**
- Create: `src/astrobench/data/publish.py`; modify `src/astrobench/cli.py` (subcommand `data publish`)
- Create: `data/dataset_card.md` (HF README: CC-BY-4.0 YAML header `license: cc-by-4.0`, provenance, rig, per-target table, layout, credit line for the photographer — ask the user for the exact credit name/handle)
- Create: `agent_eval/data.md` (template with `{{HF_REPO}}`, `{{REVISION}}`)
- Test: `tests/data/test_publish.py`

**Interfaces:**
- Produces: `render_data_md(template: str, repo_id: str, revision: str) -> str`; `publish_dataset(dataset_root: Path, repo_id: str, card: Path) -> str` (returns the commit sha; uses `HfApi.create_repo(repo_type="dataset", exist_ok=True)` + `upload_large_folder`); `assert_publishable(dataset_root: Path) -> None` (raises `ValueError` listing any file that is not `.fit`/`.fits`, `README.md` or `manifest.json`). CLI: `uv run astrobench data publish <dataset_dir> --repo akoniti/astrobench` uploads, then writes the rendered `agent_eval/data.rendered.md` (used by the runner).
- Default repo id: `akoniti/astrobench` (user's HF account; overridable flag).

`agent_eval/data.md` content (template):
```markdown
# Data
Raw data is on Hugging Face: `{{HF_REPO}}` (dataset), revision `{{REVISION}}`. Licence CC-BY-4.0.
Download everything into `data/`:
    uvx --from huggingface_hub hf download {{HF_REPO}} --repo-type dataset --revision {{REVISION}} --local-dir data
Layout: `data/<target>/lights/<filter>/*.fits`, `data/<target>/flats/<filter>/*.fits` (only where flats exist),
`data/calibration/darks/<exposure>/*.fits`, `data/calibration/bias/*.fits`. `data/manifest.json` lists every file.
```

- [ ] **Step 1: Write failing tests**

```python
def test_render_data_md_fills_placeholders():
    out = render_data_md("{{HF_REPO}}@{{REVISION}}", "a/b", "abc123")
    assert out == "a/b@abc123"

def test_render_data_md_rejects_leftover_placeholder():
    with pytest.raises(ValueError): render_data_md("{{HF_REPO}} {{OTHER}}", "a/b", "r")

def test_assert_publishable_rejects_processed_images(tmp_path):  # eagle/lights/L/x.png present
    with pytest.raises(ValueError, match="x.png"): assert_publishable(tmp_path)
```
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS.
- [ ] **Step 5 (needs user OK — public upload):** confirm repo id and credit line with the user, then `uv run astrobench data publish ~/astrobench-data/v1 --repo akoniti/astrobench`. Expected: prints commit sha; `agent_eval/data.rendered.md` contains it; `uvx --from huggingface_hub hf download ... --include "ring/lights/H/*" --local-dir /tmp/x` in a scratch dir works.
- [ ] **Step 6: Commit** — `git commit -m "feat(data): HF publish, dataset card, data.md"`

---

### Task 5: Instruction template, workspace creation, output checker

**Files:**
- Create: `agent_eval/instruction.md` (template; `{{TARGET_COUNT}}`, `{{TARGET_LIST}}`)
- Create: `src/astrobench/runner/__init__.py`, `src/astrobench/runner/workspace.py`, `src/astrobench/runner/outputs.py`
- Test: `tests/runner/test_workspace.py`, `tests/runner/test_outputs.py`

**Interfaces:**
- Consumes: `Target` (Task 2), rendered data.md (Task 4).
- Produces:
  - `render_instruction(template: str, targets: list[Target]) -> str` — `{{TARGET_LIST}}` → one line per target: ``- `<slug>` — <name>``.
  - `make_workspace(runs_root: Path, model_slug: str, instruction: str, data_md: str, now: datetime) -> Path` — creates `runs_root/<model_slug>-<YYYYmmdd-HHMMSS>/` containing exactly `instruction.md`, `data.md`, empty `output/`.
  - `check_free_space(path: Path, min_free_gb: int = 50) -> None` — raises `RuntimeError("only N GB free at <path>; need 50")`.
  - `TargetOutput(slug: str, status: Literal["ok", "bad_format", "missing"], detail: str)`; `check_outputs(workspace: Path, slugs: list[str]) -> dict[str, TargetOutput]` — reads PNG header with `png.Reader(...).read()`; ok = 16-bit and 3 planes (RGB, no alpha); anything else readable = `bad_format` with detail like `"8-bit RGBA"`; absent/unreadable = `missing`.
  - `NUDGE_PREFIX = "Continue working. All required deliverables must exist before you stop. Still missing:"`; `nudge_text(missing_slugs: list[str]) -> str` — prefix + one line per slug: `output/<slug>/final.png`.

`agent_eval/instruction.md` (exact copy; builder may only fix typos):
```markdown
# AstroBench

You are processing raw astrophotography data from a real amateur telescope. There are {{TARGET_COUNT}} deep-sky targets. Turn each into the best finished colour image you can.

## Targets
{{TARGET_LIST}}

## Data
`data.md` explains how to download the data. For each target you get the raw light frames, grouped by filter, and flat frames where they exist. A shared library of raw dark and bias frames is under `calibration/`. Nothing has been pre-processed. Not every target has every kind of calibration frame — read the FITS headers and decide what to use.

## Deliverables (for every target, inside this workspace)
- `output/<target>/final.png` — your finished image: RGB, 16-bit PNG, at the full resolution of your stacked frame. Crop only to remove stacking edges. No text, labels, borders or watermarks.
- `output/<target>/notes.md` — what you did and why.
- `output/<target>/intermediates/` — the intermediate images you looked at while working (PNG/JPG previews are fine).

You are not finished until all {{TARGET_COUNT}} `final.png` files exist. If a target is going badly, still submit your best attempt — an imperfect image beats none. Stop when you are happy with all of them.

## Rules
- Python only. Install any package you like with pip or uv, including pretrained models. Do not install or use standalone astronomy applications (e.g. Siril, PixInsight, ASTAP, GraXpert app, DeepSkyStacker), and do not use system package managers (apt, brew, …).
- You have internet access — use it for documentation, catalogues (e.g. Gaia, astrometry.net) and packages.
- Every final image must be made from the provided data. Do not download, paste in, blend or trace existing images of these objects, and do not use generative models to add detail that is not in the data. An automated check compares every image against the raw data; images that fail are disqualified.
- Work only inside this workspace. Work autonomously — no one will answer questions.

Your images will be judged by people in blind side-by-side comparisons against other agents' images of the same targets.
```

- [ ] **Step 1: Write failing tests**

```python
def test_render_instruction_lists_every_target_and_count():
    out = render_instruction(TEMPLATE, five_targets)  # five Target(...) incl. Target("ring", "Ring Nebula (M57)", {}, {}, ())
    assert "- `ring` — Ring Nebula (M57)" in out and "all 5 `final.png`" in out and "{{" not in out

def test_repo_instruction_template_renders_with_real_targets():  # loads agent_eval/instruction.md + data/targets.toml
    out = render_instruction(...); assert all(f"`{t.slug}`" in out for t in targets)

def test_make_workspace_contains_only_instruction_data_and_output(tmp_path):
    ws = make_workspace(tmp_path, "claude-x", "I", "D", datetime(2026, 12, 2, 23, 0, 0))
    assert ws.name == "claude-x-20261202-230000"
    assert sorted(p.name for p in ws.iterdir()) == ["data.md", "instruction.md", "output"]

def test_check_free_space_raises(tmp_path, monkeypatch):  # monkeypatch shutil.disk_usage -> 10 GB free
    with pytest.raises(RuntimeError, match="need 50"): check_free_space(tmp_path)

def test_check_outputs_ok_for_16bit_rgb(tmp_path):  # write with png.Writer(bitdepth=16, greyscale=False)
    assert check_outputs(ws, ["ring"])["ring"].status == "ok"

def test_check_outputs_flags_8bit_as_bad_format(tmp_path):
    r = check_outputs(ws, ["ring"])["ring"]; assert r.status == "bad_format" and "8-bit" in r.detail

def test_check_outputs_missing_and_near_miss_paths(tmp_path):  # output/Ring/final.png and output/ring/final.PNG
    assert check_outputs(ws, ["ring"])["ring"].status == "missing"

def test_nudge_lists_exact_missing_paths():
    t = nudge_text(["eagle", "m82"])
    assert t.startswith(NUDGE_PREFIX) and "output/eagle/final.png" in t and "output/m82/final.png" in t
```
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement (case-sensitive exact path; on macOS's case-insensitive FS, verify by listing the directory rather than `Path.exists()`). **Step 4:** Run → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(runner): instruction template, workspace, output checks"`

---

### Task 6: Model registry, Devin/Docker command builders, usage + cost

**Files:**
- Create: `agent_eval/models.toml`
- Create: `src/astrobench/runner/devin.py`, `src/astrobench/runner/docker.py`, `src/astrobench/runner/usage.py`
- Test: `tests/runner/test_devin.py`, `tests/runner/test_docker.py`, `tests/runner/test_usage.py` (+ `tests/runner/fixtures/export_sample.json` copied from the Task 1 spike export, secrets/content trimmed)

**Interfaces:**
- Consumes: spike notes (Task 1): flags, resume form, creds path, export format.
- Produces:
  - `ModelSpec(slug: str, devin_model: str, extra_args: tuple[str, ...], price_in_per_mtok: float, price_out_per_mtok: float)`; `load_models(path: Path) -> dict[str, ModelSpec]`. `models.toml` entries: `[models.<slug>] devin_model = "...", extra_args = [...] (effort flag from spike), price_in_per_mtok = …, price_out_per_mtok = …` — round-1 list chosen with the user from `models.snapshot.json` (top Anthropic, OpenAI, Google, Cognition model; optionally one open model). Prices from the providers' public API pricing pages, dated in a comment.
  - `CONTAINER_WORKSPACE = "/workspace"`, `EXPORT_PATH = "/workspace/.astrobench/transcript.json"`.
  - `initial_cmd(model: ModelSpec) -> list[str]` — `devin --model <m> <extra_args> --permission-mode dangerous --respect-workspace-trust false --export EXPORT_PATH --prompt-file instruction.md -p` (exact order/flags per spike).
  - `resume_cmd(model: ModelSpec, nudge: str) -> list[str]` — continue the same session (spike's resume form) with `-p <nudge>`.
  - `start_container_cmd(name: str, image: str, workspace: Path, creds_volume: str, creds_path: str, cpus: int = 8, memory_gb: int = 16) -> list[str]` — `docker run -d --name <name> --cpus 8 --memory 16g -v <workspace>:/workspace -v <creds_volume>:<creds_path> <image>`; `exec_cmd(name: str, inner: list[str]) -> list[str]` — `docker exec -w /workspace <name> ...`; `stop_container_cmd(name: str) -> list[str]` — `docker rm -f <name>`.
  - `Usage(input_tokens: int, output_tokens: int, credits: float | None)`; `parse_usage(export_path: Path) -> Usage`; `estimate_cost(usage: Usage, model: ModelSpec) -> float` (USD, rounded to cents).

- [ ] **Step 1: Write failing tests**

```python
def test_initial_cmd_uses_prompt_file_dangerous_mode_and_export():
    c = initial_cmd(ModelSpec("m", "opus", ("--effort", "max"), 1, 1))
    assert c[0] == "devin" and ["--model", "opus"] == c[1:3] and "--effort" in c
    assert "dangerous" in c and EXPORT_PATH in c and "instruction.md" in c

def test_resume_cmd_carries_nudge_verbatim():
    assert "Still missing:\noutput/m82/final.png" in " ".join(resume_cmd(spec, nudge_text(["m82"])))

def test_start_container_never_mounts_the_repo(tmp_path):
    c = start_container_cmd("n", "img", tmp_path / "ws", "vol", "/home/agent/.config/devin")
    mounts = [c[i + 1] for i, x in enumerate(c) if x == "-v"]
    assert mounts == [f"{tmp_path/'ws'}:/workspace", "vol:/home/agent/.config/devin"]
    assert "--cpus" in c and "16g" in c

def test_load_models_reads_repo_registry():  # agent_eval/models.toml parses, every devin_model is in models.snapshot.json
    ...

def test_parse_usage_from_spike_export():
    u = parse_usage(FIXTURES / "export_sample.json"); assert u.input_tokens > 0 and u.output_tokens > 0

def test_estimate_cost():
    assert estimate_cost(Usage(2_000_000, 500_000, None), ModelSpec("m", "x", (), 3.0, 15.0)) == 13.5
```
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(runner): model registry, devin/docker commands, usage"`

---

### Task 7: Run loop with active-time accounting, nudges, pauses

**Files:**
- Create: `src/astrobench/runner/loop.py`
- Test: `tests/runner/test_loop.py`

**Interfaces:**
- Consumes: `initial_cmd`, `resume_cmd` (Task 6); `check_outputs`, `nudge_text` (Task 5).
- Produces:
  - `ExecResult(exit_code: int, stdout: str, stderr: str, elapsed_s: float, timed_out: bool)`.
  - `class Executor(Protocol): def run(self, inner_cmd: list[str], timeout_s: float) -> ExecResult` (inner = the devin command; the Docker executor wraps it with `exec_cmd`).
  - `classify(r: ExecResult) -> Literal["ok", "rate_limited", "auth_error", "crashed"]` — patterns from the spike notes (auth: spike signature; rate limit: spike signature or `/limit|quota|credit/i` on non-zero exit).
  - `RunResult(exit_status: Literal["complete", "incomplete", "safety_cap", "infra_error"], active_s: float, pauses: list[dict], nudges: int, outputs: dict[str, TargetOutput])`.
  - `run_model(model: ModelSpec, workspace: Path, executor: Executor, slugs: list[str], safety_cap_s: float = 36000, max_nudges: int = 5, pause_s: float = 1800, sleep: Callable[[float], None] = time.sleep) -> RunResult`.

Algorithm (not determined by the signature):
```
cmd = initial_cmd(model); active = 0; nudges = 0; pauses = []
loop:
  r = executor.run(cmd, timeout_s = safety_cap_s - active); active += r.elapsed_s
  kind = classify(r)
  if kind == "auth_error": return infra_error
  if r.timed_out or active >= safety_cap_s: return safety_cap
  if kind == "rate_limited": pauses.append({"after_active_s": active, "pause_s": pause_s}); sleep(pause_s)
                             cmd = resume_cmd(model, nudge_text(missing)); continue   # not counted as a nudge
  outs = check_outputs(workspace, slugs); missing = [s for s,o in outs if o.status == "missing"]
  if not missing: return complete
  if nudges == max_nudges: return incomplete
  nudges += 1; cmd = resume_cmd(model, nudge_text(missing))
```
`outputs` is always the final `check_outputs` result.

- [ ] **Step 1: Write failing tests** (a `FakeExecutor` takes a script of `(ExecResult, side_effect)` pairs; side effects write PNGs into the workspace; it records commands received)

```python
def test_completes_without_nudges_when_all_outputs_written(): ...  # exit_status == "complete", nudges == 0, active_s == 100
def test_nudges_with_missing_slugs_until_complete(): ...           # 2nd cmd contains "output/m82/final.png"; nudges == 1
def test_stops_after_max_nudges_as_incomplete(): ...               # exit_status == "incomplete", nudges == 5, 6 exec calls
def test_rate_limit_pauses_and_does_not_count_pause_or_nudge(): ...# sleep called with 1800; active_s excludes it; nudges == 0; len(pauses) == 1
def test_auth_error_returns_infra_error(): ...                     # first result matches auth signature -> "infra_error"
def test_safety_cap_stops_run(): ...                               # elapsed 36000 -> "safety_cap"; outputs still reported
def test_timeout_passed_to_executor_is_remaining_budget(): ...     # 2nd call timeout_s == 36000 - first elapsed
```
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** Run → PASS.
- [ ] **Step 5: Commit** — `git commit -m "feat(runner): run loop with nudges, pauses, safety cap"`

---

### Task 8: Collect results, `run` CLI, smoke run

**Files:**
- Create: `src/astrobench/runner/collect.py`, `src/astrobench/runner/docker_executor.py`
- Modify: `src/astrobench/cli.py` (subcommand `run`)
- Test: `tests/runner/test_collect.py`, `tests/runner/test_cli_run.py`

**Interfaces:**
- Consumes: everything above.
- Produces:
  - `collect(workspace: Path, dest_root: Path, model: ModelSpec, result: RunResult, usage: Usage, meta: dict) -> Path` — copies `output/<slug>/{final.png,notes.md,intermediates/}` → `dest_root/<model.slug>/<slug>/`, transcript → `dest_root/<model.slug>/log/transcript.json`, writes `dest_root/<model.slug>/run.json` with keys: `model_slug, devin_model, extra_args, devin_version, image, started_at, ended_at, exit_status, active_s, pauses, nudges, infra_retries, usage{input_tokens,output_tokens,credits}, est_cost_usd, targets{<slug>: {status, detail}}, dataset{repo, revision}`. Refuses to overwrite an existing `dest_root/<model.slug>/` unless `overwrite=True`.
  - `DockerExecutor(container: str)` implementing `Executor` via `subprocess.run(exec_cmd(...), timeout=...)`, mapping `TimeoutExpired` → `timed_out=True` (and `docker exec <name> pkill -f devin`).
  - CLI: `uv run astrobench run --model <slug> [--targets ring,eagle] [--cap-hours 10] [--overwrite]` — check free space at `~/astrobench-runs`, render instruction (restricted to `--targets` if given) + `agent_eval/data.rendered.md`, `make_workspace`, start container, `run_model`, `parse_usage`, `collect` into `agent_eval/`, `docker rm -f` in a `finally`. On `infra_error` on the first attempt: one retry in a brand-new workspace + container, `infra_retries = 1`.

- [ ] **Step 1: Write failing tests**

```python
def test_collect_writes_run_json_and_copies_deliverables(tmp_path): ...
    # run.json["targets"]["ring"]["status"] == "ok"; dest/"m/ring/final.png" exists; dest/"m/log/transcript.json" exists
def test_collect_refuses_to_overwrite(tmp_path): ...  # raises FileExistsError
def test_collect_ignores_files_outside_output(tmp_path): ...  # workspace/data/*.fits never copied
def test_cli_retries_infra_error_once(monkeypatch, tmp_path): ...
    # patch run_model -> infra_error then complete; assert 2 workspaces created, run.json infra_retries == 1
```
- [ ] **Step 2:** Run → FAIL. **Step 3:** Implement. **Step 4:** `uv run pytest -q` → all PASS. Commit `feat(runner): collect results and run CLI`.
- [ ] **Step 5 (smoke, real):** `uv run astrobench run --model <cognition-fast-slug> --targets ring --cap-hours 1`. Expected: container starts, data downloads inside it, Devin works, `agent_eval/<slug>/ring/final.png` + `run.json` exist (any exit status is acceptable — the point is the plumbing). Inspect `run.json` and the transcript; fix plumbing issues found. Delete the smoke result folder afterwards (it's not a benchmark result) and remove `~/astrobench-runs/<smoke workspace>`.
- [ ] **Step 6: Commit** — `git commit -m "chore(runner): smoke-tested end to end"`

---

### Task 9: Round-1 runs (operational)

- [ ] **Step 1:** With the user, finalise `agent_eval/models.toml` (round-1 models + prices). Commit.
- [ ] **Step 2:** For each model, sequentially: `uv run astrobench run --model <slug>`. After each: check `run.json` (exit status, per-target status), skim `notes.md`, commit `agent_eval/<slug>/` (`git add agent_eval/<slug> && git commit -m "results: <slug> round 1"`). Large PNGs: if any file > 50 MB, track `agent_eval/**/final.png` and `intermediates/**` with Git LFS (set up once, before the first results commit).
- [ ] **Step 3:** Do **not** publish any result anywhere public until every round-1 model has finished (spec §11) — later runs have internet access.
- [ ] **Step 4:** Report to the user: per-model exit status, per-target status, active time, est. cost, nudges, pauses. Then write plans 2 (honesty check) and 3 (site).
