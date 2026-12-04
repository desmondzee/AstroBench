import Link from "next/link";
import { cacheLife } from "next/cache";
import HomeHero from "@/components/HomeHero";
import { latestRatings, type RatingsPayload } from "@/lib/bt";
import { heroProps, pickHero, topModels, type HeroProps } from "@/lib/content";
import { getDb } from "@/lib/db";
import { getManifest } from "@/lib/manifest";
import styles from "./page.module.css";

/**
 * The latest ratings (overall and per target), refreshed at most every five minutes. Null before the
 * first ratings run, without a database (e.g. a build with no DATABASE_URL), or if it is down: the
 * "Leading now" strip then says voting just opened instead of failing.
 */
async function ratingScopes(): Promise<RatingsPayload["scopes"] | null> {
  "use cache";
  cacheLife({ stale: 300, revalidate: 300, expire: 86400 });
  if (!process.env.DATABASE_URL) return null;
  try {
    return (await latestRatings(getDb()))?.scopes ?? null;
  } catch (err) {
    console.error("Home page: could not read ratings", err);
    return null;
  }
}

/**
 * The hero: a random passing run's model-neutral copy, re-drawn every few hours. It is chosen without
 * ratings and shown without a model name, so nothing on this page ties it to a model or a rank.
 */
async function hero(): Promise<HeroProps> {
  "use cache";
  cacheLife("hours");
  const manifest = getManifest();
  return heroProps(manifest, pickHero(manifest));
}

export default async function Home() {
  const manifest = getManifest();
  const [scopes, heroImage] = await Promise.all([ratingScopes(), hero()]);
  const top = topModels(manifest, scopes?.overall?.all ?? null);

  return (
    <>
      <HomeHero {...heroImage} />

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
          eight picks, we show you who made them and open the gallery. <Link href="/about">How it works</Link>
        </p>
      </section>
    </>
  );
}
