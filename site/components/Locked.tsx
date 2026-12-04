/* eslint-disable @next/next/no-img-element -- raw previews are pre-sized WebP from the media route */
import Link from "next/link";
import type { ReactNode } from "react";
import styles from "./Locked.module.css";

interface Props {
  /** What is hidden, e.g. "The agents’ images of this target". */
  children?: ReactNode;
  /** A model-neutral image (a target's raw preview) to dim behind the message. */
  backdrop?: string;
  /** A single line for small slots (intermediates, transcript) instead of the full card. */
  compact?: boolean;
}

/**
 * Stands in for model-labelled images until the visitor has voted: anyone who has seen one could
 * recognise it in a blind matchup. Its size never depends on the hidden image.
 */
export default function Locked({ children, backdrop, compact = false }: Props) {
  if (compact) {
    return (
      <p className={`${styles.compact} body-sm secondary`}>
        {children} <Link href="/vote">Vote to unlock</Link>
      </p>
    );
  }
  return (
    <div className={styles.card}>
      {backdrop && <img className={styles.backdrop} src={backdrop} alt="" loading="lazy" decoding="async" />}
      <div className={styles.content}>
        <p className="h3">Vote to unlock the gallery</p>
        <p className="body secondary measure">
          {children} Agent names stay off every image until you have voted, so none can sway a blind pick.
          Finish a round of eight pairs to see them all.
        </p>
        <Link href="/vote" className="button">
          Start voting
        </Link>
      </div>
    </div>
  );
}

/** Holds the place of gated images while the unlock is checked: the locked card's shape, empty. */
export function LockedPending() {
  return <div className={styles.pending} />;
}
