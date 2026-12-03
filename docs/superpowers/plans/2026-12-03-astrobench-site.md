# AstroBench Site and Publish Pipeline Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** A lean voting site that is privately deployed until launch. It covers blind pairwise votes (8 per session, then a reveal), a Bradley-Terry leaderboard, target and run pages, and an about page. It is fed by a publish step that turns `agent_eval/` into web images and a manifest.

**Architecture:**
- **Publish step.** A Python subpackage, `astrobench.publish`, reads `run.json` and `honesty.json`. It writes web derivatives and two manifests:
  - a public manifest for pages;
  - a server-only vote index that maps opaque image ids to models.
- **Site.** A Next.js App Router app in `site/` (pnpm, TypeScript, plain CSS modules). Server routes keep sessions and votes in Postgres. Ratings are recomputed by a cron route into a `ratings` table.
- **Privacy.** Model names never reach the browser before the reveal. Voting images live under opaque ids that are used nowhere else.

**Tech Stack:**
- Python 3.12 + uv: pillow, numpy, pypng, and boto3 for S3-compatible media upload.
- Site: Node 24 + pnpm, Next.js 15, React 19, TypeScript, the `postgres` driver, and vitest with `@electric-sql/pglite` for database tests.
- Hosting: Vercel, with Neon Postgres via the Vercel Marketplace.

**Spec:** `docs/superpowers/specs/2026-12-02-astrobench-design.md` §8 (website) and §9 (publish pipeline). It depends on plan 2's `honesty.json`, including `match` and `ref_shape`.

## Global Constraints

**Privacy and data handling**
- Pages are dark and sparse in the spirit of sunday.ai: large type, lots of whitespace, image first, one primary action per page. There are exactly 4 nav items (Vote, Leaderboard, Targets, About) and a tiny footer.
- The footer and About page carry the credit line verbatim: **Data: Liu Hao — https://starlightnights.netlify.app**. The site code is MIT. The data is CC-BY-4.0, linked to `https://huggingface.co/datasets/akoniti/astrobench`.
- Nothing generated is committed while the round is private. That covers `site/data/` (manifests and the vote index) and `site/public/media/`. These stay gitignored until launch, because the repo is public (spec §11).
- Deployments are made with `vercel deploy` from the Mac, not from GitHub, and use Vercel Deployment Protection until launch.
- Only images with honesty status `"pass"` enter voting and target grids. `review` is treated as not yet passing. `fail`, DNF (`missing` / `bad_format`) and `review` rows show on the leaderboard with their status.
- Scoring rule (spec §6): a target with no passing image counts as a loss against every model that has a passing image for that target. Each such missing pair adds `k` pseudo-losses, where `k` is the median number of real non-skip votes per pair on that target (minimum 1).

**Voting and ratings**
- Sessions have 8 matchups, with each target appearing at most twice per session. Left/right is random. Choices are `"left"`, `"right"` and `"skip"` (shown as "can't decide"). Skips are stored but not rated.
- Pools come from the session-start question "Do you do astrophotography?": `"astro"`, `"public"`, or `"unknown"` if skipped. The leaderboard pool toggle offers all, astro and public.
- **Abuse limits:**
  - A vote less than **1500 ms** after the matchup was shown is stored with `fast=true` and excluded from ratings.
  - Each `ip_hash` gets at most **300 votes per hour**; beyond that the API returns 429.
  - `ip_hash` is `sha256(ip + IP_SALT)`. No raw IPs are stored.
- **Ratings:** Bradley-Terry by MM iterations. Display is `1000 + 400·log10(strength / geometric_mean(strength))`. Intervals are 95% from 200 bootstrap resamples of votes. Ratings are computed overall and per target, for each pool. They are recomputed by `/api/cron/ratings` (Vercel cron, hourly, `Authorization: Bearer ${CRON_SECRET}`), never per vote.

**Images**

| Derivative | Format | Size | Path |
|---|---|---|---|
| Vote | WebP q90 | 2560 px long edge | `v/<id>.webp` |
| Zoom | WebP q92 | full resolution | `z/<id>.webp` |
| Display | WebP q88 | 1600 px | `runs/<model>/<target>/final.webp` |
| Intermediates | WebP | 1280 px | `runs/<model>/<target>/i/<n>.webp`, at most 40 per run-target, evenly sampled |
| Raw preview | WebP | display size | `runs/<model>/<target>/raw.webp`, warped into the output's geometry |

- `<id>` is `sha256(f"{model}/{target}/{VOTE_ID_SALT}")[:20]`.
- All images are converted from 16-bit with ordered dithering to 8-bit.
- `MEDIA_BASE_URL` is the prefix for all of these. Locally it is `/media`.

## Review Focus

1. **Model identity leaking before the reveal**, via image URLs, the HTML, the session API payload or the manifest shipped to the client. The vote API returns only opaque ids. Tests: `test_vote_ids_not_derivable_from_display_paths` (Task 1) and `session api payload has no model names` (Task 4).
2. **A model with a failed, missing or under-review image for a target.** It is never sampled for that target, and the leaderboard shows the status rather than hiding the row. Tests: `sampler excludes non-pass images` (Task 4) and `leaderboard rows include dnf and fail` (Task 6).
3. **A target with fewer than 2 passing images, or a manifest with no pairs.** The session uses the remaining targets. If no pair exists at all, `/vote` shows a calm "voting opens soon" state instead of erroring. Test: `sampler skips targets with <2 passing` (Task 4).
4. **Double submission or a replayed vote** for the same session and index. It is idempotent: the first vote stands and the API returns 409. Test: `second vote on same idx is 409` (Task 4).
5. **Mobile.** Images stack vertically and pinch-zoom works on both, with no horizontal page scroll at 375 px. This is checked manually in Task 5's verification step, in the preview at 375×812.

---

### Task 1: Publish — derivatives and manifests

**Files:**
- Create: `src/astrobench/publish/__init__.py`, `src/astrobench/publish/derive.py`, `src/astrobench/publish/manifest.py`, `src/astrobench/publish/commands.py`
- Modify: `src/astrobench/cli.py` (add the `publish` group), `.gitignore` (`/site/data/`, `/site/public/media/`, `/site/node_modules/`, `/site/.next/`, `/site/.vercel/`)
- Test: `tests/publish/test_derive.py`, `tests/publish/test_manifest.py`

**Interfaces:**
- Consumes: `load_rgb` and `Match.from_json` (plan 2), `run.json`, `honesty.json`, `data/packed`, `data/targets.toml`.
- Produces:
  - `to_8bit(rgb01: np.ndarray) -> np.ndarray`: uint8, using a 4×4 Bayer ordered dither.
  - `write_webp(rgb8, path, long_edge: int | None, quality: int) -> tuple[int, int]`: returns the written (w, h).
  - `vote_id(model: str, target: str, salt: str) -> str`.
  - `raw_preview(packed_root, slug, match: Match, out_shape, path) -> None`. It takes the geometry-reference raw frame (as in plan 2's `build_reference`), auto-stretches it (median / MAD asinh), and warps it with `match` inverted into the output's pixel grid.
  - `build(agent_eval: Path, packed: Path, out_data: Path, out_media: Path, salt: str) -> None`. It writes:
    - `out_data/manifest.json` (public). Its keys are:
      - `targets[]`: slug, name, description, rawPreviews;
      - `models[]`: slug, label, lab, `estCostUsd`, `activeS`, `exitStatus`;
      - `runs[]`: model, target, status (`pass`, `review`, `fail`, `missing`, `bad_format`), display, raw, `intermediates[]`, notes, width, height;
      - `instructionMd`;
      - `transcripts{model: "runs/<model>/transcript.json"}`.
    - `out_data/vote-index.json` (server only): `{ "<id>": {"model", "target", "w", "h"} }`, for status `pass` only.
    - The media files.
  - The transcript is reduced to `[{role, text, tools: [{name, args}]}]`, with each string capped at 2000 characters. Emails and keys are re-scrubbed with the existing `collect.py` scrubber.
  - CLI: `astrobench publish build [--agent-eval agent_eval] [--out-data site/data] [--out-media site/public/media]`. It reads the salt from the env var `VOTE_ID_SALT` and refuses to run without it.
  - CLI: `astrobench publish upload --media site/public/media --bucket B --endpoint URL --prefix P`. It uses boto3 against an S3-compatible store (Cloudflare R2 or S3) and only uploads changed files (ETag/size).
  - Labels and labs come from a new `agent_eval/models.toml` key `label = "Claude Opus 5.5"` and `lab = "Anthropic"`, added for every round-1 entry.

- [ ] **Step 1:** Write the failing tests:
  - `test_to_8bit_monotone_and_full_range`;
  - `test_write_webp_long_edge`;
  - `test_vote_ids_not_derivable_from_display_paths`: the id doesn't contain the model or target, and differs across salts;
  - `test_build_excludes_non_pass_from_vote_index`;
  - `test_build_manifest_lists_dnf_and_fail_runs`;
  - `test_build_scrubs_email_from_transcript`;
  - `test_build_requires_salt_env`;
  - `test_intermediates_capped_at_40_evenly`;
  - `test_raw_preview_matches_output_shape`.
- [ ] **Step 2:** Run `uv run pytest tests/publish -q`. Expected: FAIL.
- [ ] **Step 3:** Implement as specified. Target names and descriptions are a new `[targets.<slug>]` `name` / `blurb` in `data/targets.toml`, one line each.
- [ ] **Step 4:** Run `uv run pytest -q`. Expected: PASS.
- [ ] **Step 5:** Commit `publish: web derivatives, public manifest and private vote index`.

### Task 2: Site scaffold, design system and data access

**Files:**
- Create: `site/` (Next.js App Router, TypeScript, created with `pnpm create next-app site --ts --app --eslint --no-tailwind --src-dir=false --import-alias "@/*"`)
- Create: `site/app/layout.tsx`, `site/app/globals.css`, `site/components/Nav.tsx`, `site/components/Footer.tsx`, `site/lib/manifest.ts`, `site/vitest.config.ts`
- Test: `site/lib/manifest.test.ts`

**Interfaces:**
- Produces:
  - `getManifest(): Manifest` and `getVoteIndex(): VoteIndex`. Both are server-only (`import "server-only"`) and read `site/data/*.json` once.
  - `mediaUrl(path: string): string`, which applies `process.env.NEXT_PUBLIC_MEDIA_BASE_URL ?? "/media"`.
  - The TypeScript types `Manifest`, `Run`, `ModelInfo`, `Target` and `VoteIndex`, mirroring Task 1's JSON keys exactly.

- [ ] **Step 1:** Load the `frontend-design:frontend-design` skill.
  - Open https://www.sunday.ai/ in the preview and lift the computed type scale, weights, letter-spacing, spacing rhythm and nav and footer treatment.
  - Write these as CSS custom properties in `globals.css` on a near-black background (an explicit `body` background) with off-white text.
  - Use one self-hosted variable font via `next/font`.
- [ ] **Step 2:** Write the failing `manifest.test.ts`: it parses a fixture manifest; `mediaUrl` handles leading slashes; it throws a clear error if `site/data/manifest.json` is missing, telling you to run `astrobench publish build`.
- [ ] **Step 3:** Run `pnpm -C site vitest run`. Expected: FAIL. Then implement, and expected: PASS.
- [ ] **Step 4:** Run `pnpm -C site build`. Expected: success, with layout, nav (Vote, Leaderboard, Targets, About) and footer credit rendering.
- [ ] **Step 5:** Commit `site: scaffold, design tokens, layout and manifest access`.

### Task 3: Database schema and access layer

**Files:**
- Create: `site/db/schema.sql`, `site/lib/db.ts`, `site/lib/db.test.ts`

**Interfaces:**
- Produces:
  - Schema:
    - `sessions(id uuid pk, created_at timestamptz, pool text, ip_hash text, matchups jsonb, shown_at timestamptz[])`. `matchups[i]` is `{target, leftId, rightId}`.
    - `votes(session_id uuid, idx int, target text, model_left text, model_right text, choice text check in ('left','right','skip'), pool text, fast bool, ip_hash text, voted_at timestamptz, primary key(session_id, idx))`.
    - `ratings(computed_at timestamptz, payload jsonb)`.
  - The `Db` interface: `query<T>(sql: string, params?: unknown[]): Promise<T[]>`. Two implementations: `postgresDb(url)` (the `postgres` driver, for production) and `pgliteDb()` (tests).
  - `migrate(db)` applies `schema.sql` idempotently (`create table if not exists`).

- [ ] **Step 1:** Write the failing `db.test.ts` against `pgliteDb()`: `migrate` runs twice without error; inserting a vote with the same (session_id, idx) twice raises a unique violation.
- [ ] **Step 2:** Run it. Expected: FAIL. Then implement, and expected: PASS.
- [ ] **Step 3:** Commit `site: postgres schema and db layer`.

### Task 4: Matchup sampling and the session, vote and reveal APIs

**Files:**
- Create: `site/lib/sampling.ts`, `site/lib/sessions.ts`, `site/app/api/session/route.ts`, `site/app/api/vote/route.ts`, `site/app/api/session/[id]/reveal/route.ts`
- Test: `site/lib/sampling.test.ts`, `site/lib/sessions.test.ts`

**Interfaces:**
- Consumes: `getVoteIndex`, `Db`.
- Produces:
  - `sampleSession(index: VoteIndex, pairCounts: Map<string, number>, rng: () => number, n = 8): Matchup[]`.
    - `Matchup` is `{target, leftId, rightId}`, and the pair key is `target|modelA|modelB` with models sorted.
    - Least-voted pairs come first, ties are broken randomly, and each target appears at most twice. If fewer pairs exist, it returns fewer.
  - `createSession(db, index, pool, ipHash, rng) -> {id, matchups: {target, left: {id, w, h}, right: {id, w, h}}[]}`. The payload contains no model names.
  - `recordVote(db, index, {sessionId, idx, choice}, ipHash, now) -> "ok" | "duplicate" | "rate_limited" | "bad_request"`. It sets `fast` from `shown_at[idx]`, or from the previous vote time. `shown_at[idx]` is set by `markShown(db, sessionId, idx, now)`, which the client calls when a matchup is displayed (`POST /api/vote` with `{event: "shown"}`).
  - `reveal(db, index, sessionId) -> {picks: {target, chosenModel, otherModel, choice}[], favourite: {model, count} | null} | "incomplete"`.
  - Routes:
    - `POST /api/session {pool}` returns 200 with the session.
    - `POST /api/vote` returns 200, 409 (duplicate), 429 or 400.
    - `GET /api/session/:id/reveal` returns 200, or 403 until all matchups are voted.
    - `ip_hash` is taken from `x-forwarded-for` and `IP_SALT`.

- [ ] **Step 1:** Write the failing tests:
  - `sampling.test.ts`:
    - `prefers least-voted pairs`;
    - `at most two per target`;
    - `sampler excludes non-pass images`, where the index only has pass entries and the sampler must never invent ids;
    - `sampler skips targets with <2 passing`;
    - `random left/right is balanced over 1000 sessions (40–60%)`.
  - `sessions.test.ts` (pglite):
    - `session api payload has no model names` (the JSON string contains no model slug);
    - `second vote on same idx is 409`;
    - `vote under 1500ms after shown is fast`;
    - `301st vote in an hour from same ip_hash is rate_limited`;
    - `reveal is incomplete until all voted`;
    - `reveal names models and favourite`.
- [ ] **Step 2:** Run `pnpm -C site vitest run`. Expected: FAIL. Then implement, and expected: PASS.
- [ ] **Step 3:** Commit `site: matchup sampling and session/vote/reveal APIs`.

### Task 5: The `/vote` experience

**Files:**
- Create: `site/app/vote/page.tsx`, `site/app/vote/VoteClient.tsx`, `site/components/PairViewer.tsx`, `site/components/Reveal.tsx`, and CSS modules for each

**Interfaces:**
- Consumes: the Task 4 routes and `mediaUrl`.
- Flow:
  1. One-tap pool question ("Do you do astrophotography?" Yes / No / Skip), then `POST /api/session`.
  2. For each matchup:
     - two images side by side on desktop and stacked under 768 px;
     - synced pan and zoom: wheel or pinch zooms both, drag pans both, and double-click or tap toggles a 1:1 zoom that swaps in the `z/<id>.webp` full-resolution file;
     - `←` / `→` keys and two buttons, plus a small "can't decide";
     - progress dots ●●●○○○○○;
     - `shown` is posted when both images have loaded;
     - the next pair is preloaded.
  3. After #8, the reveal shows each pick (thumbnail, "you picked Claude Opus 5.5 over GPT-6.2 Sol"), the favourite model, and two CTAs: "Vote again" and "Leaderboard".
- An empty index shows "Voting opens soon."

- [ ] **Step 1:** Implement the components. Keep client JavaScript small, with no UI libraries. Pointer events handle the pan and zoom.
- [ ] **Step 2: Verify.**
  1. Run `pnpm -C site dev`, with a local Postgres from Docker (`docker run -d --name ab-pg -e POSTGRES_PASSWORD=dev -p 5432:5432 postgres:17`) and `DATABASE_URL` set.
  2. Complete a full session in the preview at 1440×900 and at 375×812.
  3. Confirm the following:
     - no horizontal scroll;
     - zoom is synced on both;
     - the network tab shows no model names before the reveal;
     - a 9th vote attempt gets 409 or 403;
     - the reveal is correct against the `votes` table.
  4. Remove the `ab-pg` container afterwards.
- [ ] **Step 3:** Commit `site: voting flow with synced zoom and reveal`.

### Task 6: Ratings and `/leaderboard`

**Files:**
- Create: `site/lib/bt.ts`, `site/lib/bt.test.ts`, `site/app/api/cron/ratings/route.ts`, `site/app/leaderboard/page.tsx`, `site/vercel.json` (`{"crons":[{"path":"/api/cron/ratings","schedule":"0 * * * *"}]}`)

**Interfaces:**
- Produces:
  - `bradleyTerry(wins: Map<string, Map<string, number>>, models: string[], iters = 500): Map<string, number>`, which returns display ratings.
  - `bootstrapCI(votes: Vote[], models: string[], rng, n = 200): Map<string, [number, number]>`.
  - `computeRatings(votes, manifest): RatingsPayload`, where the payload is `{scopes: {[scope: "overall" | target]: {[pool: "all" | "astro" | "public"]: Row[]}}, computedAt}` and `Row` is `{model, rating, ci: [lo, hi], votes, status?: "fail" | "dnf" | "review"}`. It applies the pseudo-loss rule and excludes `fast` votes and skips.
  - The cron route checks `CRON_SECRET`, computes, and inserts into `ratings`. The leaderboard reads the latest row.

- [ ] **Step 1:** Write the failing `bt.test.ts`:
  - `recovers known strengths from simulated votes` (rank order exact; ratings within ±40);
  - `equal models have overlapping CIs`;
  - `pseudo-losses rank a DNF model below an equal model`;
  - `fast votes and skips are ignored`;
  - `leaderboard rows include dnf and fail`.
- [ ] **Step 2:** Run it. Expected: FAIL. Then implement, and expected: PASS.
- [ ] **Step 3:** Build `/leaderboard`. It has a scope selector (Overall plus 5 targets), a pool toggle (All / Astro / Public), and columns for rank, model (with its lab), rating ± CI as a small interval bar, votes, est. cost, active time and status. Below the table is the note: "Estimates — API-equivalent cost from token counts; runs used a subscription." Before any ratings exist, it says "Leaderboard appears once votes come in."
- [ ] **Step 4:** Commit `site: Bradley-Terry ratings, cron recompute and leaderboard`.

### Task 7: Home, targets, runs and about pages

**Files:**
- Create: `site/app/page.tsx`, `site/app/targets/page.tsx`, `site/app/targets/[slug]/page.tsx`, `site/components/BeforeAfter.tsx`, `site/app/runs/[model]/[target]/page.tsx`, `site/components/Transcript.tsx`, `site/app/about/page.tsx`

**Interfaces:**
- Consumes: `getManifest`, `mediaUrl`, and the latest ratings.
- Pages are statically generated from the manifest (`generateStaticParams`), except where they read ratings (revalidate 300 s).

- [ ] **Step 1:** Implement the pages to spec §8:
  - **`/`:** a full-bleed hero, which is the top-rated passing image (or a fixed pick before votes exist) with no model label. It has one line ("Same raw telescope data. Different AI agents. You judge."), a "Start voting" CTA, a strip of the current top 3 models, and one paragraph.
  - **`/targets/[slug]`:** a grid of passing finals (display size), each linking to its run page, and a `BeforeAfter` slider between `raw.webp` and `final.webp` for the selected run. It has the credit line.
  - **`/runs/[model]/[target]`:** the final image, the status (with honesty reasons if not `pass`), cost and time, `notes.md` rendered as markdown (`react-markdown`), an intermediates strip, and a collapsed transcript (`<details>` per step).
  - **`/about`:** method, the verbatim `instruction.md` (from the manifest), rules, the harness note ("all models run in the same stock Devin CLI"), the honesty check summary, the data link with the CC-BY credit, licences, and how to cite.
- [ ] **Step 2:** Verify in the preview at 1440 and 375 widths: every page renders from a real `astrobench publish build` output; the before/after slider lines up stars; and there is no horizontal scroll.
- [ ] **Step 3:** Commit `site: home, targets, runs and about pages`.

### Task 8: Private deployment

**Needs the user:** `vercel login`; a Neon Postgres added to the project through the Vercel Marketplace; and the media host choice (Cloudflare R2 recommended for zero egress fees, or Vercel Blob) with its credentials, entered via `request_secret`.

- [ ] **Step 1:** Run `vercel link` (project `astrobench`), then enable Deployment Protection (Vercel Authentication) for all deployments, including production.
- [ ] **Step 2:** Set the environment variables `DATABASE_URL`, `IP_SALT`, `CRON_SECRET`, `NEXT_PUBLIC_MEDIA_BASE_URL` and `VOTE_ID_SALT` (build only). The salts are random 32-byte hex.
- [ ] **Step 3:** Run these steps:
  1. `VOTE_ID_SALT=… uv run astrobench publish build`.
  2. `uv run astrobench publish upload …`, under an unguessable prefix (a random 128-bit segment).
  3. Run the migration with a one-off `pnpm -C site tsx db/migrate.ts`.
  4. `vercel deploy --prod` from `site/`.
- [ ] **Step 4:** Smoke test signed in:
  - one full voting session;
  - the reveal;
  - the cron route run manually with the secret;
  - the leaderboard showing ratings;
  - logged out: the deployment returns the Vercel auth wall.
- [ ] **Step 5:** Commit the deploy config (`site/vercel.json`, docs in `site/README.md`). Generated data and media stay uncommitted.
