// Unified diffs, as git and GitHub write them: each line coloured by what it does.
// Job files keep a diff as Markdown (`diff.md` is a ```diff fence). Preview unwraps that fence.
import { el } from "./dom";

const FENCE = /^```(?:diff|patch)?[^\n]*\n([\s\S]*?)\n```\s*$/;

export type DiffKind = "add" | "del" | "hunk" | "meta" | "ctx";

/** The unified diff inside a ```diff fence, or the text as it is. */
export function diffBody(text: string): string {
  const raw = String(text || "").replace(/\r\n?/g, "\n");
  const found = FENCE.exec(raw.trim());
  return found ? found[1] : raw;
}

/** True when the file is a diff, by name or by the first lines of its text. */
export function isDiffFile(name: string, text = ""): boolean {
  if (/(^|\/)diff\.md$/i.test(name) || /\.(diff|patch)$/i.test(name)) return true;
  const body = diffBody(text).trimStart();
  return body.startsWith("diff --git ") || body.startsWith("--- ") || /^```(?:diff|patch)\b/.test(String(text || "").trim());
}

export function diffKind(line: string): DiffKind {
  if (line.startsWith("+++") || line.startsWith("---") || line.startsWith("diff ") || line.startsWith("index ")
    || line.startsWith("new file") || line.startsWith("deleted file") || line.startsWith("similarity ")
    || line.startsWith("dissimilarity ") || line.startsWith("rename ") || line.startsWith("copy ")
    || line.startsWith("old mode") || line.startsWith("new mode") || line.startsWith("Binary ")) {
    return "meta";
  }
  if (line.startsWith("@@")) return "hunk";
  if (line.startsWith("+")) return "add";
  if (line.startsWith("-")) return "del";
  return "ctx";
}

type Make = (tag: string, props?: Record<string, unknown> | null, ...kids: unknown[]) => HTMLElement;

/** A unified diff as lines. `make` is `el`, or the Markdown renderer's injected maker. */
export function renderDiff(text: string, make: Make = el as Make): HTMLElement {
  const lines = diffBody(text).replace(/\n$/, "").split("\n");
  return make("pre", { class: "diff-view", tabindex: 0 }, lines.map((line) =>
    make("span", { class: `diff-line diff-${diffKind(line)}`, text: line || " " })));
}

/** The job file pane: the diff, filling the file box. */
export function diffView(text: string, opts: { focus?: string } = {}): HTMLElement {
  const view = renderDiff(text);
  view.classList.add("file");
  if (opts.focus) view.setAttribute("data-focus", opts.focus);
  return view;
}
