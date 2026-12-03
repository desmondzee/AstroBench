import Link from "next/link";
import styles from "./page.module.css";

// Placeholder until Task 7 puts the top-rated image behind the hero.
export default function Home() {
  return (
    <>
      <section className={`${styles.hero} container`}>
        <h1 className={`${styles.headline} display`}>
          <span>Same raw telescope data.</span> <span>Different AI agents.</span>{" "}
          <span>You judge.</span>
        </h1>
        <Link href="/vote" className="button">
          Start voting
        </Link>
      </section>

      <section className={`${styles.about} container`}>
        <p className="body measure">
          Every agent received the same unprocessed frames from a backyard telescope and the same
          written brief. Each one calibrated, stacked and processed them into a finished photo on
          its own. You see two results side by side with the names hidden and pick the one you
          would rather look at. After eight picks, we show you who made them.
        </p>
      </section>
    </>
  );
}
