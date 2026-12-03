import type { Metadata } from "next";
import { connection } from "next/server";
import { Suspense } from "react";
import { getManifest, getVoteIndex } from "@/lib/manifest";
import { sampleSession } from "@/lib/sampling";
import VoteClient from "./VoteClient";
import styles from "./page.module.css";

export const metadata: Metadata = { title: "Vote" };

export default function VotePage() {
  return (
    <Suspense fallback={null}>
      <Vote />
    </Suspense>
  );
}

async function Vote() {
  // The vote index is read per request, so swapping site data never needs a rebuild.
  await connection();
  if (sampleSession(getVoteIndex(), new Map(), Math.random, 1).length === 0) {
    return (
      <section className={`${styles.closed} container`}>
        <h1 className="h1">Voting opens soon.</h1>
      </section>
    );
  }
  // Target names only: model names stay on the server until the reveal.
  const targetNames = Object.fromEntries(getManifest().targets.map((t) => [t.slug, t.name]));
  return <VoteClient targetNames={targetNames} />;
}
