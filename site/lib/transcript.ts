/** One step of a published transcript (`runs/<model>/transcript.json`). */
export interface TranscriptStep {
  role: string;
  text: string;
  tools: { name: string; args: unknown }[];
  /** One line for the collapsed step, computed once at parse time. */
  summary: string;
}

const isRecord = (value: unknown): value is Record<string, unknown> =>
  typeof value === "object" && value !== null && !Array.isArray(value);

/** Validate and normalise fetched transcript JSON, tolerating missing fields per step. */
export function parseTranscript(data: unknown): TranscriptStep[] {
  if (!Array.isArray(data)) throw new Error("This file is not a transcript.");
  return data.filter(isRecord).map((step) => {
    const text = typeof step.text === "string" ? step.text : "";
    const tools = Array.isArray(step.tools)
      ? step.tools.filter(isRecord).map((tool) => ({ name: String(tool.name ?? "tool"), args: tool.args }))
      : [];
    const role = typeof step.role === "string" ? step.role : "unknown";
    return { role, text, tools, summary: stepSummary({ text, tools }) };
  });
}

/** One line for a collapsed step: its first line of text, or the tools it called. */
export function stepSummary(step: Pick<TranscriptStep, "text" | "tools">, max = 120): string {
  // Scan line by line up to the first non-empty one; steps can hold very long tool output.
  let line = "";
  for (let start = 0; start < step.text.length && !line; ) {
    const end = step.text.indexOf("\n", start);
    line = step.text.slice(start, end === -1 ? undefined : end).trim();
    start = end === -1 ? step.text.length : end + 1;
  }
  const summary = line || step.tools.map((t) => t.name).join(", ");
  if (!summary) return "(empty)";
  return summary.length > max ? `${summary.slice(0, max - 1)}…` : summary;
}

/** Tool arguments for display: a lone command as plain text, anything else as indented JSON. */
export function formatArgs(args: unknown): string {
  if (args == null) return "";
  if (typeof args === "string") return args;
  if (isRecord(args)) {
    const keys = Object.keys(args);
    if (keys.length === 1 && typeof args[keys[0]] === "string") return args[keys[0]] as string;
  }
  return JSON.stringify(args, null, 2);
}
