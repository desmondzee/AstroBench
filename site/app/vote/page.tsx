import type { Metadata } from "next";
import { connection } from "next/server";
import { Suspense } from "react";
import { getManifest, getVoteIndex } from "@/lib/manifest";
import { sampleSession } from "@/lib/sampling";
import VoteClient from "./VoteClient";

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
  const open = sampleSession(getVoteIndex(), new Map(), Math.random, 1).length > 0;
  // Target names only: model names stay on the server until the reveal.
  const targetNames = open ? Object.fromEntries(getManifest().targets.map((t) => [t.slug, t.name])) : {};
  return <VoteClient open={open} targetNames={targetNames} />;
}
