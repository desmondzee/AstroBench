import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";
import { latestRatings, RATING_POOLS, type RatingPool, type Row, type RowStatus } from "@/lib/bt";
import { getDb } from "@/lib/db";
import { getManifest, type ModelInfo } from "@/lib/manifest";
import styles from "./page.module.css";

export const metadata: Metadata = { title: "Leaderboard" };

type SearchParams = Promise<Record<string, string | string[] | undefined>>;

const POOL_LABELS: Record<RatingPool, string> = { all: "All", astro: "Astro", public: "Public" };
const STATUS_LABELS: Record<RowStatus, string> = { fail: "Fail", dnf: "DNF", review: "In review" };

const UPDATED = new Intl.DateTimeFormat("en-GB", { dateStyle: "medium", timeStyle: "short", timeZone: "UTC" });

export default function LeaderboardPage({ searchParams }: PageProps<"/leaderboard">) {
  return (
    <div className="container">
      <header className={styles.intro}>
        <h1 className="h1">Leaderboard</h1>
        <p className="body secondary measure">
          Bradley-Terry ratings from blind pairwise votes. Bars show 95% intervals. Recomputed hourly.
        </p>
      </header>
      {/* Reads the URL and the database, so it renders per request. */}
      <Suspense fallback={null}>
        <Board searchParams={searchParams} />
      </Suspense>
    </div>
  );
}

function pick<T extends string>(value: string | string[] | undefined, allowed: readonly T[], fallback: T): T {
  return allowed.includes(value as T) ? (value as T) : fallback;
}

function hrefFor(scope: string, pool: RatingPool): string {
  const params = new URLSearchParams();
  if (scope !== "overall") params.set("scope", scope);
  if (pool !== "all") params.set("pool", pool);
  const query = params.toString();
  return query ? `/leaderboard?${query}` : "/leaderboard";
}

/** "California Nebula (NGC 1499)" -> "California Nebula": the catalogue number is in the title. */
const shortName = (name: string) => name.replace(/\s*\([^)]*\)\s*$/, "");

async function Board({ searchParams }: { searchParams: SearchParams }) {
  const params = await searchParams;
  const manifest = getManifest();
  const payload = await latestRatings(getDb());
  if (!payload) return <p className="h3 secondary">Leaderboard appears once votes come in.</p>;

  const scopes = [{ slug: "overall", name: "Overall" }, ...manifest.targets];
  const scope = pick(params.scope, scopes.map((s) => s.slug), "overall");
  const pool = pick(params.pool, RATING_POOLS, "all");
  const rows = payload.scopes[scope]?.[pool] ?? [];
  const models = new Map(manifest.models.map((m) => [m.slug, m]));
  // Show ratings once there are real votes or status rows, whose pseudo-losses move the ratings.
  // Overall has no status rows of its own, so any target's statuses count for it. Without either,
  // every rating is 1000 and the table would mean nothing.
  const hasStatus = (scopeRows: Row[] | undefined) => scopeRows?.some((row) => row.status) ?? false;
  const hasRows =
    rows.some((row) => row.votes > 0) ||
    (scope === "overall" ? Object.values(payload.scopes).some((s) => hasStatus(s[pool])) : hasStatus(rows));

  return (
    <>
      <div className={styles.controls}>
        <nav aria-label="Target" className={styles.options}>
          {scopes.map(({ slug, name }) => (
            <Link
              key={slug}
              href={hrefFor(slug, pool)}
              title={name}
              className={styles.option}
              aria-current={slug === scope ? "true" : undefined}
            >
              {shortName(name)}
            </Link>
          ))}
        </nav>
        <nav aria-label="Voters" className={styles.options}>
          {RATING_POOLS.map((p) => (
            <Link
              key={p}
              href={hrefFor(scope, p)}
              className={styles.option}
              aria-current={p === pool ? "true" : undefined}
            >
              {POOL_LABELS[p]}
            </Link>
          ))}
        </nav>
      </div>

      {hasRows ? (
        <>
          <RatingsTable rows={rows} models={models} />
          <p className={`${styles.note} label secondary`}>
            Estimates — API-equivalent cost from token counts; runs used a subscription.
          </p>
        </>
      ) : (
        <p className="h3 secondary">No votes from this group yet.</p>
      )}
      <p className={`${styles.updated} label`}>Updated {UPDATED.format(new Date(payload.computedAt))} UTC</p>
    </>
  );
}

function formatCost(usd: number | null | undefined): string {
  return usd == null ? "—" : `$${usd.toFixed(2)}`;
}

function formatDuration(seconds: number | undefined): string {
  if (seconds == null) return "—";
  const minutes = Math.round(seconds / 60);
  if (minutes < 60) return `${minutes} min`;
  return `${Math.floor(minutes / 60)} h ${minutes % 60} min`;
}

function RatingsTable({ rows, models }: { rows: Row[]; models: Map<string, ModelInfo> }) {
  // Every interval bar shares one axis so they can be compared down the column.
  let lo = Math.min(...rows.map((r) => r.ci[0]));
  let hi = Math.max(...rows.map((r) => r.ci[1]));
  const pad = Math.max((hi - lo) * 0.05, 10);
  lo -= pad;
  hi += pad;
  const at = (rating: number) => `${(((rating - lo) / (hi - lo)) * 100).toFixed(2)}%`;

  return (
    <div className={styles.scroll}>
      <table className={styles.table}>
        <thead>
          <tr>
            <th scope="col" className={styles.rank}>
              #
            </th>
            <th scope="col">Model</th>
            <th scope="col">Rating</th>
            <th scope="col" className={styles.num}>
              Votes
            </th>
            <th scope="col" className={styles.num}>
              Est. cost
            </th>
            <th scope="col" className={styles.num}>
              Active time
            </th>
            <th scope="col">Status</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((row, i) => {
            const model = models.get(row.model);
            const [ciLo, ciHi] = row.ci;
            return (
              <tr key={row.model} className={row.status ? styles.unrated : undefined}>
                <td className={styles.rank}>{i + 1}</td>
                <td>
                  <span className={styles.model}>{model?.label ?? row.model}</span>
                  <span className={`${styles.lab} label`}>{model?.lab}</span>
                </td>
                <td>
                  <div className={styles.rating}>
                    <span className={styles.value}>
                      {Math.round(row.rating)}
                      <span className={`${styles.range} secondary`}>
                        {Math.round(ciLo)}–{Math.round(ciHi)}
                      </span>
                    </span>
                    <span
                      className={styles.bar}
                      role="img"
                      aria-label={`95% interval ${Math.round(ciLo)} to ${Math.round(ciHi)}`}
                    >
                      <span
                        className={styles.interval}
                        style={{ left: at(ciLo), width: `calc(${at(ciHi)} - ${at(ciLo)})` }}
                      />
                      <span className={styles.point} style={{ left: at(row.rating) }} />
                    </span>
                  </div>
                </td>
                <td className={styles.num}>{row.votes}</td>
                <td className={styles.num}>{formatCost(model?.estCostUsd)}</td>
                <td className={styles.num}>{formatDuration(model?.activeS)}</td>
                <td>{row.status && <span className={`${styles.status} label`}>{STATUS_LABELS[row.status]}</span>}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
