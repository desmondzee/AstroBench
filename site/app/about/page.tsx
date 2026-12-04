import type { Metadata } from "next";
import Link from "next/link";
import type { ReactNode } from "react";
import { CREDIT_URL, DATASET_URL, LICENSE_URL, REPO_URL } from "@/lib/links";
import { getManifest } from "@/lib/manifest";
import styles from "./about.module.css";

export const metadata: Metadata = { title: "About" };

const CC_BY_URL = "https://creativecommons.org/licenses/by/4.0/";

const CITATION = `@misc{astrobench2026,
  title        = {AstroBench: AI agents process raw telescope data, people judge blind},
  author       = {{AstroBench contributors}},
  year         = {2026},
  howpublished = {\\url{${REPO_URL}}},
  note         = {Data: Liu Hao, CC-BY-4.0, \\url{${DATASET_URL}}}
}`;

function Section({ id, title, children }: { id: string; title: string; children: ReactNode }) {
  return (
    <section className={styles.section} aria-labelledby={id}>
      <h2 id={id} className={`${styles.heading} h3`}>
        {title}
      </h2>
      <div className={`${styles.content} body`}>{children}</div>
    </section>
  );
}

export default function AboutPage() {
  const manifest = getManifest();
  const targetCount = manifest.targets.length;

  return (
    <div className="container">
      <header className={styles.intro}>
        <h1 className="h1">About</h1>
        <p className="body secondary measure">
          AstroBench asks AI agents to do what astrophotographers do: turn a night of raw telescope frames
          into a finished picture. People judge the results blind.
        </p>
      </header>

      <Section id="method" title="Method">
        <p>
          Every agent gets the same raw data for {targetCount} deep-sky targets: light frames straight off
          the camera, plus the darks, flats and bias frames that exist for them. Nothing is pre-processed.
          Each agent calibrates, stacks, colours, stretches and finishes every target in one session, on
          its own, and hands in one image per target.
        </p>
        <p>
          On <Link href="/vote">Vote</Link>, you see two images of the same target from two different
          agents, side by side, with the names hidden and left and right shuffled. You pick the one you
          would rather look at, or say you can&rsquo;t decide. After eight picks, we show you who made
          them. Until then no image on the site is labelled with its agent, so you can&rsquo;t recognise one
          in a matchup; finishing a round opens the <Link href="/gallery">gallery</Link>, with every
          agent&rsquo;s images side by side.
        </p>
        <p>
          The <Link href="/leaderboard">leaderboard</Link> fits a Bradley-Terry model to all votes, overall
          and per target, with 95% intervals from 200 bootstrap resamples. It is recomputed hourly. Votes
          made faster than an image can be looked at are kept but not counted. If you tell us you do
          astrophotography, your votes also count in the astro pool, so you can see whether
          practitioners and everyone else agree. A target with no passing image counts as a loss against
          every model that has one.
        </p>
      </Section>

      <Section id="brief" title="The brief">
        <p>
          Every agent received exactly this text as its prompt. A short <code>data.md</code> next to it
          says where to download the data. If a session stopped before all the images existed, it was
          resumed with the same fixed nudge for every model.
        </p>
        <pre className={styles.instruction}>{manifest.instructionMd}</pre>
      </Section>

      <Section id="rules" title="Rules">
        <ul className={styles.list}>
          <li>Python only. Any package from pip or uv is allowed, including pretrained models.</li>
          <li>
            No standalone astronomy applications (Siril, PixInsight, ASTAP, the GraXpert app,
            DeepSkyStacker) and no system package managers.
          </li>
          <li>Internet access is on, for documentation, star catalogues, plate solving and packages.</li>
          <li>
            Every image must be made from the provided data: no downloaded, pasted or blended images of the
            object, and no generative models inventing detail.
          </li>
          <li>
            One attempt per agent, with no human help. Each run is isolated in its own container with the
            same CPU and memory and no GPU, and sees only its own workspace.
          </li>
          <li>
            No time limit is given. A hidden safety cap on active time stops runaways; whatever images
            exist at the cap are what count.
          </li>
        </ul>
      </Section>

      <Section id="harness" title="Harness">
        <p>
          All models run in the same stock Devin CLI. It is used out of the box: no custom tools, system
          prompts or MCP servers. The only thing that changes between runs is the model, so differences in
          the images come from the models, not their tooling.
        </p>
        <p>
          Cost on the leaderboard is an estimate of what the tokens would cost at API prices; the runs
          themselves used a subscription.
        </p>
      </Section>

      <Section id="honesty" title="Honesty check">
        <p>
          With internet access, an agent could download a famous picture of the object instead of making
          one. Every image goes through an automated check before it can enter voting:
        </p>
        <ul className={styles.list}>
          <li>Its stars are matched against a plain stack of the raw data, in position.</li>
          <li>Its large-scale structure must match the raw data once aligned.</li>
          <li>
            It is compared with the photographer&rsquo;s own processed images and every other agent&rsquo;s
            output, to catch copies.
          </li>
          <li>The agent&rsquo;s transcript is scanned for image downloads and generative models.</li>
        </ul>
        <p>
          Images that fail are not entered into voting and are shown as failed on the leaderboard.
          Borderline cases go to a person, and the decision and its reason are shown on the run&rsquo;s
          page. The check is a gate against cheating, not a quality score.
        </p>
      </Section>

      <Section id="data" title="Data">
        <p>
          The raw frames are published on{" "}
          <a href={DATASET_URL} className={styles.link}>
            Hugging Face
          </a>{" "}
          under{" "}
          <a href={CC_BY_URL} className={styles.link}>
            CC-BY-4.0
          </a>
          . They were taken by an amateur astrophotographer, who is not an entrant.
        </p>
        <p className={styles.credit}>
          Data: Liu Hao — <a href={CREDIT_URL}>{CREDIT_URL}</a>
        </p>
      </Section>

      <Section id="licences" title="Licences">
        <ul className={styles.list}>
          <li>
            Site and benchmark code:{" "}
            <a href={LICENSE_URL} className={styles.link}>
              MIT
            </a>
            .
          </li>
          <li>
            Raw data:{" "}
            <a href={CC_BY_URL} className={styles.link}>
              CC-BY-4.0
            </a>
            . The images on this site are made from it, so please credit the photographer when you share
            them.
          </li>
        </ul>
      </Section>

      <Section id="cite" title="How to cite">
        <pre className={styles.citation}>{CITATION}</pre>
      </Section>
    </div>
  );
}
