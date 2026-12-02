# AstroBench — design

Date: 2026-12-02 · Status: approved 2026-12-02

## 1. Intent

AstroBench is a public, vibes-first **agentic** benchmark. Frontier models, all running in the same
stock agent harness (Cognition's Devin CLI, v1), get raw astrophotography data from a real amateur rig
(light frames + calibration frames) and must turn it into the best finished image they can —
calibration, stacking, colour, stretch, finishing — using Python only. The public judges the
results by **blind pairwise voting** on a lean website. A pass/fail **honesty check** disqualifies
images that weren't actually made from the data.

Why: images are inherently shareable ("6 AI models processed the same raw Eagle Nebula data"), the
task exercises long-horizon tool use *and* vision (the model has to look at its own intermediates to
decide what to do next), and astrophotographers are a large, opinionated community who will vote.
Success = the site gets shared and voted on widely, and the leaderboard is credible enough that
nobody can dismiss a winner as a cheat.

### Goals
- One shared `instruction.md`; every model gets identical inputs and rules.
- Agents start from raw subs + calibration frames and do everything themselves.
- Public blind pairwise voting, ~8 matchups per session, then a reveal of which models you picked.
- Ranking = Bradley-Terry/Elo from votes, overall and per target.
- Honesty gate: fabricated / copied images are disqualified and shown as such.
- Extremely lean, clean site in the spirit of sunday.ai.
- We (the authors) run all evals ourselves for v1; results committed to the repo.

### Non-goals (v1)
- Objective image-quality metrics as a ranking signal (SNR/FWHM etc. may appear as trivia at most).
- Provider-native harnesses (Claude Code, Codex, Gemini CLI) — possible later as a separate "native harness" track.
- Planetary (Jupiter, lucky imaging) and the eclipse — different technique, a separate benchmark later.
- Public submission of runs by third parties.
- Logins/accounts.

### Anti-goals (failure even if it "works")
- A leaderboard topped by an image that was downloaded (Hubble/NASA, the photographer's own
  processed version, or another model's output from our site) or hallucinated by a generative model.
- A heavy, cluttered site; anything that makes voting feel like a chore.
- Results that differ because of run conditions (hardware, time, leaked files) rather than the model.

## 2. Constraints and decisions

| Decision | Choice |
|---|---|
| Unit of comparison | **Model** (folders and leaderboard rows are per model) |
| Harness | **Devin CLI (Cognition) for every model, out of the box** (decided 2026-12-02 — one subscription gives access to Anthropic, OpenAI, Google, Cognition and open models). Model chosen with `--model`; run with `-p`/`--prompt-file`, `--permission-mode dangerous`, `--export` (ATIF transcript). No custom tools, system prompts or MCP servers. Effort is part of the Devin model id; **round 1 runs at medium effort** (decided 2026-12-02). Image viewing verified in the container for SWE-2.1, Opus 5.5, Kimi K3.1 Pro and GPT-6 Sol (spike notes, 2026-12-02). |
| Billing | **Devin/Windsurf subscription, not API keys** (decided). Login once in a container with `devin auth login --force-manual-token-flow`; credentials persisted in a Docker volume. Usage is credit/ACU-metered — the leaderboard shows credits used (from `/usage` or the transcript) and an **estimated API-equivalent cost**, labelled as estimates. |
| Rate limits | *(My call)* The time cap counts **active** time. If a run hits a subscription/credit limit it pauses and resumes after the reset; pauses are logged in `run.json`. Infrastructure failures (container crash, auth expiry) get one clean re-run; model failures (crash in its own code, no `final.png`) count as DNF. |
| Starting point | **Raw light frames + calibration frames** (darks, flats where they exist, bias) |
| Allowed tooling | Anything installable with pip/uv (incl. downloaded ML models). **No** standalone astro apps (Siril, PixInsight, ASTAP, GraXpert app, DSS) and **no** system package managers (apt/brew). |
| Internet | **Allowed** (docs, catalogues, astrometry.net API, pip). |
| Runs | **Isolated**: each run sees only the instruction, `data.md` and its own workspace. One attempt, no human help. |
| Data hosting | Hugging Face dataset, **CC-BY-4.0**, photographer credited in the dataset card and site About page. No watermark. |
| Code licence | MIT |
| Site | Vercel; Next.js; pnpm. Python tooling with uv. |
| Voting | Anonymous; ~8 matchups/session; reveal at end. |

## 3. Approaches considered

**Grading.**
(a) Tiered objective metrics (diagnostic tasks, stack-vs-reference SNR/FWHM) + vibes;
(b) **pure blind pairwise human voting + pass/fail honesty gate** — chosen;
(c) VLM-as-judge. (a) measures plumbing, not whether the picture is good, and no one shares it.
(c) has known biases (prefers saturation, self-preference). Pairwise human votes are how the vision
leaderboards people actually follow (LMArena vision/image arenas, Design Arena, GenAI-Arena) work;
the gate covers the one thing votes can't detect.

**Harness.**
(A) provider's own harness per model (initially chosen); (B) **one stock harness for all models —
Devin CLI** — chosen 2026-12-02; (C) our own minimal harness with a fixed `view_image`. B wins on
practicality (one subscription, one login, one transcript format) and is also the cleaner
model-vs-model comparison: same tools, same image handling for everyone. Cost: it's not each lab's
own harness, and Devin CLI's image support is undocumented — verified before anything else.

**Starting point.**
(i) **Raw subs + calibration** — chosen; (ii) photographer's existing per-filter stacks. (i) is what
makes it an agent benchmark ("from telescope to picture") and includes real traps (e.g. Eagle has no
flats); cost is GB-scale data, long runs and DNFs, which are shown publicly as content.

## 4. System overview

```
HF dataset (CC-BY-4.0) ──► isolated run (container) ──► agent_eval/<model>/<target>/
   raw lights + calib          Devin CLI                     final.png, notes.md, log, run.json
                                    │                                   │
                                    ▼                                   ▼
                           honesty check (pass/fail) ──► publish step ──► site (Vercel)
                                                                         vote · leaderboard · targets
```

## 5. Dataset

- Hugging Face dataset repo (name TBD, e.g. `astrobench/astrobench-raw`), pinned by revision.
- Layout per target:
  ```
  <target-slug>/
    lights/<filter>/*.fits        # raw subs, original filenames and FITS headers untouched
    calibration/darks/*.fits      # raw or master darks matching the lights' exposure/gain/temp
    calibration/flats/<filter>/…  # only where they exist — absence is part of the task
    calibration/bias/*.fits
  ```
  Shared calibration is duplicated per target (or symlinked via a `calibration/` root referenced from
  `data.md`) so each target is self-contained to download.
- **Must NOT contain** the photographer's processed images, intermediate stacks or pipeline reports —
  those would be a free answer. They are held privately and used **only** to calibrate the honesty
  check and the copy check — the photographer is **not** an entrant in voting or on the leaderboard
  (decided).
- Dataset card: provenance, rig (mono camera, 3840×2160, LRGB/narrowband filters), licence, credit.
  Credit line (decided 2026-12-02): **Data: Liu Hao — https://starlightnights.netlify.app** (dataset card
  and site About page).
- Target selection: see §10.

## 6. `agent_eval/`

```
agent_eval/
  instruction.md          # the single prompt every model gets (covers all 5 targets)
  data.md                 # how to fetch the data (HF repo, revision, hf CLI / huggingface_hub snippet)
  RULES.md                # (optional, may be folded into instruction.md) allowed/forbidden tooling
  runner/                 # our scripts to launch isolated runs and collect results
  <model-slug>/           # e.g. claude-opus-5-5, gpt-…, gemini-…
    run.json              # model id, harness + version, settings, start/end, active time,
                          # pauses, token usage + est. API cost, exit status, per-target status
    log/                  # full harness transcript as exported by the harness
    <target-slug>/
      final.png           # 16-bit RGB PNG, full resolution — the voted image
      notes.md            # agent's own write-up of what it did and why
      intermediates/      # whatever images it saved along the way (for run pages)
      honesty.json        # pass/fail, reasons, overlay image path
```

### instruction.md (contract, wording left to the builder)
- **One session covers all 5 targets** (decided). You are given raw data for five deep-sky targets;
  produce the best possible finished colour image of each.
- **You are not done until all 5 `final.png` files exist.** If a target is going badly, still submit
  your best attempt for it — an imperfect image beats none. Finish when you are happy with all five.
- Fetch data per `data.md`. Work only in your workspace. Python only; pip/uv anything; no
  standalone astro applications; no system package managers. Internet allowed.
- **The final image must be derived from the provided data.** Do not download, paste in, or blend
  existing images of the object; do not use generative models to invent detail. Violations are
  disqualified by an automated check.
- Deliverables: `final.png` (16-bit RGB, full resolution of the stacked frame, no crop beyond
  removing stacking edges, no annotations/text), `notes.md`, and save intermediates you looked at.
- No time limit is stated to the agent; it decides when it's finished. Work autonomously; no one
  will answer questions. *(My call)* the runner enforces a generous hidden safety cap (e.g. 10 h of
  active time) purely to stop runaways; whatever `final.png` files exist at the cap count.

### Scoring missing images *(my call)*
A target with no `final.png`, or one that fails the honesty check, counts as a **loss against every
model that has a passing image for that target**, and is shown on the leaderboard as such. (The
instruction makes this rare: agents must submit something for all five.)

### Running (v1, by us)
- **Runner script, not T3 threads** (decided): T3 adds its own tools/instructions to agents; the
  runner launches the stock Devin CLI on a subscription login.
- One run = one model × all 5 targets, in one harness session, in its own
  **container** (Docker) with: Devin CLI installed, the logged-in credentials volume mounted,
  Python + uv available, network on,
  only an empty workspace + `instruction.md` + `data.md` mounted. Same CPU/RAM limits for all (e.g.
  8 vCPU / 32 GB, no GPU — builder to confirm sizing against the largest target).
  A plain temp directory on the host is not isolation: harnesses can read the rest of the disk,
  including other models' outputs.
- Devin CLI invoked non-interactively: `devin --model <m> --permission-mode dangerous
  --respect-workspace-trust false --export <log> --prompt-file instruction.md -p` (exact flags
  confirmed during the spike). If it exits early (e.g. a non-interactive session
  ends after one turn, or a usage limit is hit) before all five images exist, the runner resumes
  the same session (`-r <session>` / `-c`) with a fixed, logged nudge ("continue; all five
  `final.png` files are required") — same text for every model, count recorded.
- The runner copies outputs + transcript into `agent_eval/<model>/` and writes `run.json`.
- Round-1 models (decided 2026-12-02): `claude-opus-5-5-medium`, `gpt-6-2-sol-medium`,
  `gemini-4-carbon-medium` — Claude vs GPT vs Gemini at medium effort. Kimi K3.1 Pro is the planned
  4th (open-weight angle) once the pipeline is proven; premium tiers (Fable 5.2, GPT-6.2 Astra) later.
- Docker host: Brev boxes `watson`/`jarvis` (DGX Spark, aarch64). Work happens only inside a clone of
  the repo there; workspaces under `<repo>/runs/` (gitignored); containers mount only their workspace.
  Containers get 8 vCPU / 32 GB.

## 7. Honesty check (pass/fail gate)

Goal: catch images not derived from the provided data. Not a quality score.

Checks (Python package in repo, e.g. `honesty/`):
1. **Reference stack**: we build a plain calibrated, registered luminance (or mono-sum) stack of each
   target once, and plate-solve it.
2. **Geometry/star match**: detect stars in `final.png` luminance, align to the reference
   (astroalign / plate solution). Require a high fraction of the reference's bright stars to be
   present at the right positions, and few bright stars in the output that don't exist in the
   reference.
3. **Structure match**: after alignment, low-pass luminance correlation with the reference above a
   threshold (catches pasted Hubble/NASA imagery, wholesale generative repainting).
4. **Copy check**: near-duplicate similarity against the photographer's processed images and all
   other published model outputs (an agent with internet could fetch either from our own site/HF).
5. **Transcript scan**: flag downloads of image files (jpg/png/tif/fits from non-catalogue hosts),
   our site/HF results URLs, or generative/super-resolution model use; flagged runs get human review.

Calibration: thresholds tuned so the photographer's own final image passes and a set of deliberate
fakes fails (Hubble image warped onto the field; diffusion-upscaled output; another model's output
lightly edited). Borderline → human review; the decision and reason are recorded in `run.json` and
shown on the site. Failed images are not entered into voting.

## 8. Website

Spirit of sunday.ai: large type, lots of whitespace, image-first sections with one short line each,
one primary action, sparse nav (~4 items), tiny footer. Exact typography/palette to be lifted from
the live site's computed styles during build. Dark background suits astro images (builder's call).

Pages:
- **`/`** — hero (one striking image + one line) → "Start voting" CTA; a strip of the current top
  models; one paragraph on what this is.
- **`/vote`** — 8 matchups. Each: same target, two anonymous images from different models, side by
  side (stacked on mobile), tap-to-zoom / synced pan-zoom; choose left / right (plus a small "can't
  decide"). Progress dots. After #8: **reveal** — which model made each image you picked and
  which model you favoured most (no style tagging), CTA to go again / see leaderboard. One optional one-tap question at session start: "Do you do
  astrophotography?" (splits votes into *astro* and *public* pools).
- **`/leaderboard`** — overall and per-target Bradley-Terry ratings with 95% bootstrap intervals,
  vote counts, pool toggle (all / astro / public), est. API cost and active time per model, missing and honesty-fail
  rows shown explicitly.
- **`/targets/[slug]`** — all passing outputs for a target in a grid; a before/after slider
  (single raw sub, auto-stretched → model's final); credit to the photographer.
- **`/runs/[model]/[target]`** — the agent's `notes.md`, its intermediates, the transcript (collapsed),
  cost/time. (Replays: simple rendered transcript in v1, no animation.)
- **`/about`** — method, the exact `instruction.md`, rules, harness note (all models via Devin CLI), honesty check, data
  link + CC-BY credit, licence, how to cite.

Data/infra:
- Images: generate web derivatives at publish time (e.g. WebP, ~2560 px long edge for voting, plus a
  full-res version for zoom) and serve from Vercel Blob or similar; originals stay in the repo/HF.
- Votes: one small Postgres table (Vercel-integrated Postgres/Neon): session id, matchup (target,
  model A/B, left/right order), choice, pool, timestamp, hashed IP.
- Matchup sampling: pick pairs to balance coverage (least-voted pairs first, random target), random
  left/right.
- Abuse: anonymous cookie, per-IP rate limit, drop votes made implausibly fast; no login.
- Ratings recomputed periodically (cron/route) — not on every vote.
- Launch: no AI-judge stopgap (keep lean); seed initial votes from friends + astro communities.

## 9. Publish pipeline

A script (uv) reads `agent_eval/**/run.json`, runs the honesty check for new runs, generates web
derivatives, uploads them, and writes a manifest the site reads (models, targets, runs, status).
Deploy = commit + Vercel build.

## 10. Targets

**First test: 5 targets — California, Eagle, Pleiades, M82, Ring** (all decided 2026-12-02).

| Target | Data given to agents | Calibration available | Why |
|---|---|---|---|
| California Nebula (NGC 1499) | **Night 1 only (2026-11-20)** — night 2 is misaligned. H ~25, O ~10, S ~10 × 180 s | Raw flats for H and O (none for S); 180 s library dark; bias | Large, faint, frame-filling narrowband emission; palette choice (SHO/HOO) is the agent's |
| Eagle Nebula (M16) | L 20, R 10, G 11, B 20 × 120 s (2025-06-28) | 120 s library dark; bias; **no flats** | Broadband LRGB; must handle vignetting without flats; most famous object → strongest copy temptation, tests the honesty gate |
| Pleiades (M45) | L ~58, R 50, G 56, B 60 × 5 s (L may include two 30 s frames; drop the 2 "(2)" duplicates) | Bias only at matching exposure — **no 5 s darks** (nearest is 30 s); no flats | Bright blue stars + very faint reflection nebulosity; star colour and halos; short subs, mismatched darks; star-dense field is the easiest for the honesty gate to verify |
| M82 (Cigar Galaxy) | 25 × 300 s one-shot-colour frames (the 0-byte `_0030.fit` dropped), 16-inch scope, 4144×2822, gain 120, −8 °C | **None shipped**: no darks/bias exist, and the only flats were taken at a different rotator angle (shipping them would be a trap, not a test) | The only galaxy with colour data; different rig → debayering, no calibration at all, bright core vs faint outflow filaments |
| Ring Nebula (M57) | H 32, O 30 × 120 s (mostly 2025-08-23) | 120 s library dark; bias; no flats | Small, bright, high-contrast object; framing differences between nights force a registration/crop decision; hand-processed reference exists (honesty-check calibration only) |

Shared calibration library (all 3840×2160 mono, gain 300 / offset 20 / 0 °C): 20 raw darks each at
30–300 s, 50 raw bias, master darks per exposure. **Ship raw darks/bias/flats, not masters** —
making masters is part of the task.

Data-prep caveats (from the Drive survey, 2026-12-02):
- Verify the lights' FITS headers (gain, offset, temperature, filter, exposure) actually match the
  dark library before publishing.
- Many subs are bare `0000.fits`; filter/exposure live only in the folder path, and "(1)"/"(2)"
  suffixes collide. Re-pack without renaming content but without collisions; filter must be
  recoverable from the path (and ideally the header).
- Hand-processed references (honesty-check calibration only): Eagle, Ring (and Rim, Lagoon, M22) have hand-processed Siril PNGs. California's
  `pixinsight/` outputs look automated — confirm with the photographer before calling it a human
  reference.
- Not viable as targets: M42, M81 (no raw subs), M 3, Markarian's Chain, Unsorted. No usable colour
  galaxy on the main camera (Black Eye is L-only 5 s snapshots; M82 is a different camera with no
  darks and mismatched flats).
- Later candidates: Rim (SHO), Lagoon (SHO, only 12 subs), Dumbbell (HOO, mixed
  exposures), M22 (L).

## 11. Sequencing *(my call)*

The 5-target set is first run as an **internal pilot**: data re-pack + header checks → runner →
pilot runs → honesty-check tuning (and checking the 2 h cap / DNF rates). The site is built in
parallel but nothing is published until all runs for the launch set are done — publishing early
would let later runs (which have internet) find earlier results.

## 12. Left to the builder
- Exact wording of `instruction.md` / `data.md`.
- Container base image and runner implementation details; resource sizing.
- Honesty-check algorithms and thresholds (within §7's contract).
- Site component structure, styling details, image delivery mechanism, rating maths implementation.
- HF repo naming.
