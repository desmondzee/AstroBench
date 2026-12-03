"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import PairViewer from "@/components/PairViewer";
import Reveal, { type RevealData } from "@/components/Reveal";
import { mediaUrl } from "@/lib/media";
import type { Choice, Pool, SessionPayload } from "@/lib/sessions";
import styles from "./VoteClient.module.css";

type Phase =
  | { kind: "ask" }
  | { kind: "starting" }
  | { kind: "closed" }
  | { kind: "voting"; session: SessionPayload; idx: number }
  | { kind: "revealing"; session: SessionPayload }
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

const postJson = (url: string, body: unknown) =>
  fetch(url, { method: "POST", headers: { "content-type": "application/json" }, body: JSON.stringify(body) });

export default function VoteClient({ targetNames }: { targetNames: Record<string, string> }) {
  const [phase, setPhase] = useState<Phase>({ kind: "ask" });
  const [pool, setPool] = useState<Pool>("unknown");
  const [notice, setNotice] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [readyIdx, setReadyIdx] = useState(-1);
  const shown = useRef(new Set<string>());

  async function start(nextPool: Pool) {
    setPool(nextPool);
    setNotice(null);
    setPhase({ kind: "starting" });
    try {
      const res = await postJson("/api/session", { pool: nextPool });
      if (!res.ok) {
        setNotice(res.status === 429 ? MESSAGES.sessionLimit : MESSAGES.start);
        setPhase({ kind: "ask" });
        return;
      }
      const session = (await res.json()) as SessionPayload;
      setReadyIdx(-1);
      setPhase(session.matchups.length === 0 ? { kind: "closed" } : { kind: "voting", session, idx: 0 });
      window.scrollTo(0, 0);
    } catch {
      setNotice(MESSAGES.network);
      setPhase({ kind: "ask" });
    }
  }

  async function loadReveal(session: SessionPayload) {
    setNotice(null);
    setPhase({ kind: "revealing", session });
    try {
      const res = await fetch(`/api/session/${session.id}/reveal`, { cache: "no-store" });
      if (!res.ok) throw new Error(String(res.status));
      setPhase({ kind: "reveal", session, reveal: (await res.json()) as RevealData });
      window.scrollTo(0, 0);
    } catch {
      setNotice(MESSAGES.reveal);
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
              onClick={() => start(answer)}
            >
              {label}
            </button>
          ))}
          <button type="button" className={`${styles.skip} body-sm`} disabled={starting} onClick={() => start("unknown")}>
            Skip
          </button>
        </div>
        <p className={`${styles.notice} label`} role="status">
          {notice}
        </p>
      </section>
    );
  }

  if (phase.kind === "closed") {
    return (
      <section className={`${styles.closed} container`}>
        <h1 className="h1">Voting opens soon.</h1>
      </section>
    );
  }

  if (phase.kind === "revealing") {
    return (
      <section className={`${styles.closed} container`}>
        <p className="h2 secondary">{notice ? MESSAGES.reveal : "Revealing…"}</p>
        {notice && (
          <button type="button" className="button" onClick={() => loadReveal(phase.session)}>
            Try again
          </button>
        )}
      </section>
    );
  }

  if (phase.kind === "reveal") {
    return (
      <Reveal
        session={phase.session}
        reveal={phase.reveal}
        targetNames={targetNames}
        onAgain={() => start(pool)}
      />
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
      aria-label={`Pick the ${side} image`}
      aria-keyshortcuts={side === "left" ? "ArrowLeft" : "ArrowRight"}
      onClick={() => vote(side)}
    >
      {side === "left" && <kbd className={styles.key}>←</kbd>}
      This one
      {side === "right" && <kbd className={styles.key}>→</kbd>}
    </button>
  );

  return (
    <section className={`${styles.stage} container`}>
      <header className={styles.bar}>
        <div className={styles.prompt}>
          <h1 className="body">Which would you rather look at?</h1>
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
        left={matchup.left}
        right={matchup.right}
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
