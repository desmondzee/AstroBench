import { describe, expect, it } from "vitest";
import { formatArgs, parseTranscript, stepSummary } from "./transcript";

describe("stepSummary", () => {
  it("uses the first non-empty line of text, trimmed", () => {
    expect(stepSummary({ role: "assistant", text: "\n  Stacking the H frames now.\nThen O.", tools: [] })).toBe(
      "Stacking the H frames now.",
    );
  });

  it("shortens long lines with an ellipsis", () => {
    const summary = stepSummary({ role: "assistant", text: "x".repeat(300), tools: [] }, 40);
    expect(summary).toHaveLength(40);
    expect(summary.endsWith("…")).toBe(true);
  });

  it("names the tools when there is no text", () => {
    expect(
      stepSummary({ role: "assistant", text: "", tools: [{ name: "bash", args: {} }, { name: "read", args: {} }] }),
    ).toBe("bash, read");
  });

  it("falls back to a placeholder for an empty step", () => {
    expect(stepSummary({ role: "user", text: "  ", tools: [] })).toBe("(empty)");
  });
});

describe("formatArgs", () => {
  it("shows a lone command string as-is", () => {
    expect(formatArgs({ command: "ls -la" })).toBe("ls -la");
    expect(formatArgs("python stack.py")).toBe("python stack.py");
  });

  it("pretty-prints other arguments as JSON", () => {
    expect(formatArgs({ path: "a.py", line: 3 })).toBe('{\n  "path": "a.py",\n  "line": 3\n}');
  });

  it("handles missing arguments", () => {
    expect(formatArgs(undefined)).toBe("");
    expect(formatArgs(null)).toBe("");
  });
});

describe("parseTranscript", () => {
  it("normalises steps and tolerates missing fields", () => {
    expect(
      parseTranscript([
        { role: "assistant", text: "hi", tools: [{ name: "bash", args: { command: "ls" } }] },
        { role: "tool" },
        { text: "orphan", tools: "nope" },
      ]),
    ).toEqual([
      { role: "assistant", text: "hi", tools: [{ name: "bash", args: { command: "ls" } }] },
      { role: "tool", text: "", tools: [] },
      { role: "unknown", text: "orphan", tools: [] },
    ]);
  });

  it("rejects something that is not a list of steps", () => {
    expect(() => parseTranscript({ steps: [] })).toThrow(/not a transcript/i);
  });
});
