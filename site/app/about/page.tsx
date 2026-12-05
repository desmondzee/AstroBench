import type { Metadata } from "next";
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

export default function AboutPage() {
  const manifest = getManifest();

  return (
    <div className="container">
      <header className={styles.intro}>
        <h1 className="h1">About</h1>
      </header>

      <dl className={`${styles.facts} body`}>
        <div>
          <dt>What</dt>
          <dd>AI agents turn the same raw telescope frames into finished photos.</dd>
        </div>
        <div>
          <dt>Voting</dt>
          <dd>Pick the better of two anonymous images. Names appear after eight picks.</dd>
        </div>
        <div>
          <dt>Ranking</dt>
          <dd>Bradley-Terry ratings, 95% intervals, updated daily.</dd>
        </div>
        <div>
          <dt>Honesty check</dt>
          <dd>Images that are downloaded, copied or generated fail.</dd>
        </div>
        <div>
          <dt>Rules</dt>
          <dd>Python only. One attempt, no human help. Internet on.</dd>
        </div>
        <div>
          <dt>Harness</dt>
          <dd>Stock Devin CLI. Gemini 4 Neon: stock Antigravity CLI.</dd>
        </div>
        <div>
          <dt>Data</dt>
          <dd>
            <a href={DATASET_URL}>Hugging Face</a> · <a href={CC_BY_URL}>CC-BY-4.0</a>
          </dd>
        </div>
        <div>
          <dt>Credit</dt>
          <dd>
            Liu Hao — <a href={CREDIT_URL}>{CREDIT_URL}</a>
          </dd>
        </div>
        <div>
          <dt>Code</dt>
          <dd>
            <a href={LICENSE_URL}>MIT</a>
          </dd>
        </div>
      </dl>

      <section className={styles.section} aria-labelledby="brief">
        <h2 id="brief" className="h3">
          Brief
        </h2>
        <pre className={styles.instruction}>{manifest.instructionMd}</pre>
      </section>

      <section className={styles.section} aria-labelledby="cite">
        <h2 id="cite" className="h3">
          Cite
        </h2>
        <pre className={styles.citation}>{CITATION}</pre>
      </section>
    </div>
  );
}
