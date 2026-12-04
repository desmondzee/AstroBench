"use client";
/* eslint-disable @next/next/no-img-element -- vote derivatives are pre-sized WebP from the media route; re-encoding them would alter what is judged */

import Link from "next/link";
import { useEffect, useRef } from "react";
import { favourites } from "@/lib/favourites";
import { mediaUrl } from "@/lib/media";
import type { Reveal as RevealResult, SessionPayload } from "@/lib/sessions";
import styles from "./Reveal.module.css";

/** `GET /api/session/[id]/reveal`: picks in matchup order plus slug -> display label. */
export type RevealData = RevealResult & { labels: Record<string, string> };

interface Props {
  session: SessionPayload;
  reveal: RevealData;
  targetNames: Record<string, string>;
  onAgain: () => void;
}

const list = new Intl.ListFormat("en", { type: "conjunction" });
const times = (n: number) => (n === 1 ? "once" : n === 2 ? "twice" : `${n} times`);

export default function Reveal({ session, reveal, targetNames, onAgain }: Props) {
  const label = (slug: string) => reveal.labels[slug] ?? slug;
  const top = favourites(reveal.picks);
  const section = useRef<HTMLElement>(null);

  // The last pick button is gone; start keyboard and screen-reader users at the result.
  useEffect(() => section.current?.focus({ preventScroll: true }), []);

  return (
    <section ref={section} tabIndex={-1} className={`${styles.reveal} container`}>
      <header className={styles.head}>
        {top ? (
          <>
            <p className="label secondary">{top.models.length > 1 ? "Your favourites" : "Your favourite"}</p>
            <h1 className="display">{list.format(top.models.map(label))}</h1>
            <p className="body secondary">
              Picked {times(top.count)}
              {top.models.length > 1 ? " each" : ""} out of {reveal.picks.length}.
            </p>
          </>
        ) : (
          <>
            <p className="label secondary">No favourite</p>
            <h1 className="display">Too close to call.</h1>
            <p className="body secondary">You couldn’t decide on any of the {reveal.picks.length} pairs.</p>
          </>
        )}
        <div className={styles.actions}>
          <Link href="/gallery" className="button">
            See the full gallery
          </Link>
          <button type="button" className="button button-quiet" onClick={onAgain}>
            Vote again
          </button>
          <Link href="/leaderboard" className="button button-quiet">
            Leaderboard
          </Link>
        </div>
      </header>

      <ol className={styles.picks}>
        {reveal.picks.map((pick, i) => {
          const matchup = session.matchups[i];
          // The stored vote decides which image was picked.
          const shownIds = pick.choice === "skip" ? [matchup.left.id, matchup.right.id] : [matchup[pick.choice].id];
          return (
            <li key={i} className={styles.pick}>
              <div className={styles.thumbs} data-count={shownIds.length}>
                {shownIds.map((id) => (
                  <img key={id} src={mediaUrl(`v/${id}.webp`)} alt="" loading="lazy" decoding="async" />
                ))}
              </div>
              <p className="label secondary">{targetNames[pick.target] ?? pick.target}</p>
              <p className="body-sm">
                {pick.choice === "skip" ? (
                  <>
                    You couldn’t decide between <span className={styles.name}>{label(pick.chosenModel)}</span> and{" "}
                    <span className={styles.name}>{label(pick.otherModel)}</span>
                  </>
                ) : (
                  <>
                    You picked <strong className={`${styles.name} ${styles.chosen}`}>{label(pick.chosenModel)}</strong> over{" "}
                    <span className={styles.name}>{label(pick.otherModel)}</span>
                  </>
                )}
              </p>
            </li>
          );
        })}
      </ol>
    </section>
  );
}
