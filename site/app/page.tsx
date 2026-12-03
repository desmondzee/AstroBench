/* eslint-disable @next/next/no-img-element -- display derivatives are pre-sized WebP on the media host */
import Link from "next/link";
import { cacheLife } from "next/cache";
import { latestRatings, type Row } from "@/lib/bt";
import { pickHero, topModels } from "@/lib/content";
import { getDb } from "@/lib/db";
import { shortName } from "@/lib/format";
import { getManifest, mediaUrl } from "@/lib/manifest";
import styles from "./page.module.css";

/**
 * Overall ratings across all voters, refreshed at most every five minutes. Null before the
 * first ratings run, without a database (e.g. a build with no DATABASE_URL), or if it is down:
 * the home page then falls back to a fixed hero instead of failing.
 */
async function overallRatings(): Promise<Row[] | null> {
  "use cache";
  cacheLife({ stale: 300, revalidate: 300, expire: 86400 });
  if (!process.env.DATABASE_URL) return null;
  try {
    return (await latestRatings(getDb()))?.scopes.overall?.all ?? null;
  } catch (err) {
    console.error("Home page: could not read ratings", err);
    return null;
  }
}

export default async function Home() {
  const manifest = getManifest();
  const rows = await overallRatings();
  const hero = pickHero(manifest, rows);
  const top = topModels(manifest, rows);
  const heroTarget = manifest.targets.find((t) => t.slug === hero?.target);

  return (
    <>
      <section className={styles.hero}>
        {hero && (
          // The hero is never labelled with its model: the home page should not prime votes.
          <img
            className={styles.heroImage}
            src={mediaUrl(hero.display)}
            alt={heroTarget ? `The ${shortName(heroTarget.name)}, processed by one of the agents` : ""}
            width={hero.width}
            height={hero.height}
            fetchPriority="high"
            decoding="async"
          />
        )}
        <div className={`${styles.heroContent} container`}>
          <h1 className={`${styles.headline} display`}>
            <span>Same raw telescope data.</span> <span>Different AI agents.</span> <span>You judge.</span>
          </h1>
          <div className={styles.heroFoot}>
            <Link href="/vote" className="button">
              Start voting
            </Link>
            {heroTarget && <p className={`${styles.caption} label`}>{shortName(heroTarget.name)}</p>}
          </div>
        </div>
      </section>

      <section className={`${styles.leaders} container`} aria-labelledby="leaders-title">
        <h2 id="leaders-title" className={`${styles.leadersTitle} label`}>
          Leading now
        </h2>
        {top.length > 0 ? (
          <>
            <ol className={styles.strip}>
              {top.map(({ model, rating }, i) => (
                <li key={model.slug} className={styles.leader}>
                  <span className={`${styles.rank} label tabular`}>{i + 1}</span>
                  <span className={`${styles.leaderName} h3`}>{model.label}</span>
                  <span className="label secondary">
                    {model.lab} · <span className="tabular">{Math.round(rating)}</span>
                  </span>
                </li>
              ))}
            </ol>
            <Link href="/leaderboard" className={`${styles.more} body-sm`}>
              Full leaderboard
            </Link>
          </>
        ) : (
          <p className="body secondary">Voting just opened. The leaderboard fills in as votes come in.</p>
        )}
      </section>

      <section className={`${styles.about} container`}>
        <p className="body measure">
          Every agent received the same unprocessed frames from a backyard telescope and the same written
          brief. Each one calibrated, stacked and processed them into a finished photo on its own. You see
          two results side by side with the names hidden and pick the one you would rather look at. After
          eight picks, we show you who made them. <Link href="/about">How it works</Link>
        </p>
      </section>
    </>
  );
}
