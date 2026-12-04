"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import PairViewer, { type PairImage } from "@/components/PairViewer";
import Reveal, { type RevealData } from "@/components/Reveal";
import { mediaUrl } from "@/lib/media";
import type { Choice, Pool, SessionPayload } from "@/lib/sessions";
import styles from "./VoteClient.module.css";

type Phase =
  | { kind: "ask" }
  /** `again`: a follow-up session, so the pool question isn't shown again. */
  | { kind: "starting"; again: boolean }
  | { kind: "failed"; message: string }
  | { kind: "closed" }
  | { kind: "voting"; session: SessionPayload; idx: number }
  | { kind: "revealing"; session: SessionPayload; failed: boolean }
  | { kind: "reveal"; session: SessionPayload; reveal: RevealData };

const POOL_ANSWERS: { label: string; pool: Pool }[] = [
  { label: "Yes", pool: "astro" },
  { label: "No", pool: "public" },
];

const MESSAGES = {
  sessionLimit: "Too many sessions from your connection right now. Try again later.",
  voteLimit: "You’ve reached the hourly vote limit. Try again later.",
  network: "Couldn’t reach the server. Check your connection and try again.",
  vote: "That vote didn’t go through. Try again.",
  start: "Couldn’t start a session. Try again.",
  reveal: "Couldn’t load your results.",
};

/** A matchup image for the viewer: the 2560 px vote file, and the full-size one for zooming in. */
const voteImage = ({ id, w, h }: SessionPayload["matchups"][number]["left"]): PairImage => ({
  src: mediaUrl(`v/${id}.webp`),
  zoomSrc: mediaUrl(`z/${id}.webp`),
  w,
  h,
});

const postJson = (url: string, body: unknown) =>
  fetch(url, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });

/** Full-height screen with one line of large text and optional actions: closed, loading, errors. */
function Message({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <section className={`${styles.message} container`}>
      <h1 className={`h2 ${styles.messageTitle}`} aria-live="polite">
        {title}
      </h1>
      {children && <div className={styles.answers}>{children}</div>}
    </section>
  );
}

/**
 * The voting flow. `open` is false when the vote index can't make a single matchup, in which case
 * the page only says voting opens soon.
 */
export default function VoteClient({ open, targetNames }: { open: boolean; targetNames: Record<string, string> }) {
  const [phase, setPhase] = useState<Phase>(open ? { kind: "ask" } : { kind: "closed" });
  const [pool, setPool] = useState<Pool>("unknown");
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [readyIdx, setReadyIdx] = useState(-1);
  const shown = useRef(new Set<string>());
  const stage = useRef<HTMLElement>(null);

  async function start(nextPool: Pool, again: boolean) {
    setPool(nextPool);
    setNotice(null);
    setPhase({ kind: "starting", again });
    window.scrollTo(0, 0);
    try {
      const res = await postJson("/api/session", { pool: nextPool });
      if (!res.ok) {
        setPhase({ kind: "failed", message: res.status === 429 ? MESSAGES.sessionLimit : MESSAGES.start });
        return;
      }
      const session = (await res.json()) as SessionPayload;
      setReadyIdx(-1);
      setPhase(session.matchups.length === 0 ? { kind: "closed" } : { kind: "voting", session, idx: 0 });
    } catch {
      setPhase({ kind: "failed", message: MESSAGES.network });
    }
  }

  async function loadReveal(session: SessionPayload) {
    setNotice(null);
    setPhase({ kind: "revealing", session, failed: false });
    try {
      const res = await fetch(`/api/session/${session.id}/reveal`, { cache: "no-store" });
      if (!res.ok) throw new Error(String(res.status));
      setPhase({ kind: "reveal", session, reveal: (await res.json()) as RevealData });
      window.scrollTo(0, 0);
    } catch {
      setPhase({ kind: "revealing", session, failed: true });
    }
  }

  async function vote(choice: Choice) {
    if (phase.kind !== "voting" || busy) return;
    const { session, idx } = phase;
    setBusy(true);
    setNotice(null);
    try {
      const res = await postJson("/api/vote", { sessionId: session.id, idx, choice });
      // 409: this matchup already has a vote (e.g. a double submit), so it is safe to move on.
      if (res.ok || res.status === 409) {
        if (idx + 1 < session.matchups.length) {
          setPhase({ kind: "voting", session, idx: idx + 1 });
        } else {
          await loadReveal(session);
        }
      } else {
        setNotice(res.status === 429 ? MESSAGES.voteLimit : MESSAGES.vote);
      }
    } catch {
      setNotice(MESSAGES.network);
    } finally {
      setBusy(false);
    }
  }

  const voting = phase.kind === "voting" ? phase : null;
  const ready = voting !== null && readyIdx === voting.idx;

  const onReady = useCallback(() => {
    if (!voting) return;
    setReadyIdx(voting.idx);
    const key = `${voting.session.id}/${voting.idx}`;
    if (shown.current.has(key)) return;
    shown.current.add(key);
    // Fire and forget: the server only uses it to time the vote.
    postJson("/api/vote", { sessionId: voting.session.id, idx: voting.idx, event: "shown" }).catch(() => {});
  }, [voting]);

  // The pick buttons are rebuilt for every pair; if focus went with them, park it on the stage so
  // keyboard and screen-reader users stay in the flow.
  useEffect(() => {
    if (voting && (!document.activeElement || document.activeElement === document.body)) {
      stage.current?.focus({ preventScroll: true });
    }
  }, [voting]);

  // Warm the cache with the next pair while this one is judged.
  useEffect(() => {
    const next = voting?.session.matchups[voting.idx + 1];
    if (!next) return;
    for (const image of [next.left, next.right]) new Image().src = mediaUrl(`v/${image.id}.webp`);
  }, [voting?.session.matchups, voting?.idx]);

  // ← and → pick a side.
  const voteRef = useRef(vote);
  useEffect(() => {
    voteRef.current = vote;
  });
  useEffect(() => {
    if (!voting) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.repeat || e.altKey || e.ctrlKey || e.metaKey || e.shiftKey || !ready) return;
      if (e.key === "ArrowLeft" || e.key === "ArrowRight") {
        e.preventDefault();
        voteRef.current(e.key === "ArrowLeft" ? "left" : "right");
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [voting, ready]);

  switch (phase.kind) {
    case "closed":
      return <Message title="Voting opens soon." />;
    case "starting":
      if (phase.again) return <Message title="Finding eight new pairs…" />;
      break;
    case "failed":
      return (
        <Message title={phase.message}>
          <button type="button" className="button button-quiet" onClick={() => start(pool, true)}>
            Try again
          </button>
          <Link href="/leaderboard" className={`${styles.skip} body-sm`}>
            Leaderboard
          </Link>
        </Message>
      );
    case "revealing":
      return (
        <Message title={phase.failed ? MESSAGES.reveal : "Revealing…"}>
          {phase.failed && (
            <button type="button" className="button" onClick={() => loadReveal(phase.session)}>
              Try again
            </button>
          )}
        </Message>
      );
    case "reveal":
      return (
        <Reveal
          session={phase.session}
          reveal={phase.reveal}
          targetNames={targetNames}
          onAgain={() => start(pool, true)}
        />
      );
  }

  if (phase.kind === "ask" || phase.kind === "starting") {
    const starting = phase.kind === "starting";
    return (
      <section className={`${styles.ask} container`}>
        <div className={styles.askText}>
          <h1 className="h1">Do you do astrophotography?</h1>
          <p className="body secondary measure">
            Eight pairs of the same night sky, processed by different AI agents. Pick the one you’d rather look
            at. We reveal who made them at the end.
          </p>
        </div>
        <div className={styles.answers}>
          {POOL_ANSWERS.map(({ label, pool: answer }) => (
            <button
              key={answer}
              type="button"
              className={`button ${styles.answer}`}
              disabled={starting}
              onClick={() => start(answer, false)}
            >
              {label}
            </button>
          ))}
          <button
            type="button"
            className={`${styles.skip} body-sm`}
            disabled={starting}
            onClick={() => start("unknown", false)}
          >
            Skip
          </button>
        </div>
      </section>
    );
  }

  const { session, idx } = phase;
  const matchup = session.matchups[idx];
  const total = session.matchups.length;
  const pickButton = (side: "left" | "right") => (
    <button
      type="button"
      className={`button button-quiet ${styles.pick}`}
      disabled={!ready || busy}
      aria-keyshortcuts={side === "left" ? "ArrowLeft" : "ArrowRight"}
      onClick={() => vote(side)}
    >
      {side === "left" && (
        <kbd className={styles.key} aria-hidden="true">
          ←
        </kbd>
      )}
      This one
      {/* Hidden spans drop out of the accessible name, so it follows the layout. */}
      <span className={styles.srOnly}>
        (the <span className={styles.sideWide}>{side}</span>
        <span className={styles.sideStacked}>{side === "left" ? "top" : "bottom"}</span> image)
      </span>
      {side === "right" && (
        <kbd className={styles.key} aria-hidden="true">
          →
        </kbd>
      )}
    </button>
  );

  return (
    <section ref={stage} tabIndex={-1} aria-labelledby="vote-prompt" className={`${styles.stage} container`}>
      <header className={styles.bar}>
        <div className={styles.prompt}>
          <h1 id="vote-prompt" className="body">
            Which would you rather look at?
          </h1>
          <p className="label secondary">{targetNames[matchup.target] ?? matchup.target}</p>
        </div>
        <div
          className={styles.dots}
          role="progressbar"
          aria-valuemin={0}
          aria-valuemax={total}
          aria-valuenow={idx}
          aria-valuetext={`Pair ${idx + 1} of ${total}`}
        >
          {session.matchups.map((_, i) => (
            <span key={i} className={styles.dot} data-state={i < idx ? "done" : i === idx ? "current" : undefined} />
          ))}
        </div>
      </header>

      <PairViewer
        key={`${session.id}/${idx}`}
        left={voteImage(matchup.left)}
        right={voteImage(matchup.right)}
        captions={{ left: pickButton("left"), right: pickButton("right") }}
        onReady={onReady}
      />

      <footer className={styles.foot}>
        <button type="button" className={`${styles.skip} body-sm`} disabled={busy} onClick={() => vote("skip")}>
          Can’t decide
        </button>
        <p className={`${styles.notice} label`} role="status">
          {notice}
        </p>
        <p className={`${styles.hint} label`}>
          <span className={styles.hintPointer}>Scroll to zoom both · drag to pan · double-click for 1:1</span>
          <span className={styles.hintTouch}>Pinch to zoom both · tap for 1:1</span>
        </p>
      </footer>
    </section>
  );
}
