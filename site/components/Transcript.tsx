"use client";

import { memo, useState, type SyntheticEvent } from "react";
import { formatArgs, parseTranscript, type TranscriptStep } from "@/lib/transcript";
import styles from "./Transcript.module.css";

const PAGE = 100;

type State =
  | { kind: "idle" }
  | { kind: "loading" }
  | { kind: "error" }
  | { kind: "ready"; steps: TranscriptStep[] };

/**
 * The agent's session transcript, collapsed. It is fetched only when opened (transcripts are
 * large), and each step is its own `<details>` whose body renders only once expanded.
 */
export default function Transcript({ src, note }: { src: string; note: string }) {
  const [state, setState] = useState<State>({ kind: "idle" });
  const [shown, setShown] = useState(PAGE);

  const load = async () => {
    setState({ kind: "loading" });
    try {
      const res = await fetch(src);
      if (!res.ok) throw new Error(`HTTP ${res.status}`);
      setState({ kind: "ready", steps: parseTranscript(await res.json()) });
    } catch {
      setState({ kind: "error" });
    }
  };

  const onToggle = (e: SyntheticEvent<HTMLDetailsElement>) => {
    if (e.currentTarget.open && (state.kind === "idle" || state.kind === "error")) void load();
  };

  return (
    <details className={styles.transcript} onToggle={onToggle}>
      <summary className={styles.summary}>
        <span className="h3">Transcript</span>
        <span className="label secondary">{note}</span>
      </summary>

      {state.kind === "loading" && <p className="body-sm secondary">Loading…</p>}
      {state.kind === "error" && (
        <p className="body-sm secondary">
          The transcript could not be loaded.{" "}
          <button type="button" className={styles.link} onClick={() => void load()}>
            Try again
          </button>
        </p>
      )}
      {state.kind === "ready" && (
        <>
          <p className="label secondary">{state.steps.length} steps</p>
          <ol className={styles.steps}>
            {state.steps.slice(0, shown).map((step, i) => (
              <Step key={i} index={i + 1} step={step} />
            ))}
          </ol>
          {shown < state.steps.length && (
            <button type="button" className="button button-quiet" onClick={() => setShown((n) => n + PAGE)}>
              Show {Math.min(PAGE, state.steps.length - shown)} more
            </button>
          )}
        </>
      )}
    </details>
  );
}

// Memoised: "Show more" re-renders the list, and earlier steps never change.
const Step = memo(function Step({ index, step }: { index: number; step: TranscriptStep }) {
  const [open, setOpen] = useState(false);
  return (
    <li>
      <details className={styles.step} onToggle={(e) => setOpen(e.currentTarget.open)}>
        <summary className={styles.stepSummary}>
          <span className={`${styles.index} label tabular`}>{index}</span>
          <span className={`${styles.role} label`}>{step.role}</span>
          <span className={styles.line}>{step.summary}</span>
        </summary>
        {open && (
          <div className={styles.body}>
            {step.text && <p className={styles.text}>{step.text}</p>}
            {step.tools.map((tool, i) => (
              <div key={i} className={styles.tool}>
                <span className="label secondary">{tool.name}</span>
                <pre className={styles.args}>{formatArgs(tool.args)}</pre>
              </div>
            ))}
          </div>
        )}
      </details>
    </li>
  );
});
