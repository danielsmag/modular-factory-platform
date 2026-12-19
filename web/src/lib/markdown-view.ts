// Markdown files open as a preview, with a Preview / Markdown toggle like VS Code and Cursor.
// The choice is kept per key (a file, a prompt, a job file) so a redraw does not flip it back.
import { el } from "./dom";
import { isMarkdownPath, renderMarkdown, splitHeader } from "./markdown";

export type MdMode = "preview" | "source";

const modes = new Map<string, MdMode>();

export function isMarkdown(path: string): boolean {
  return isMarkdownPath(path);
}

export function mdMode(key: string): MdMode {
  return modes.get(key) ?? "preview";
}

export function setMdMode(key: string, mode: MdMode): void {
  modes.set(key, mode);
}

/** Preview / Markdown, defaulting to Preview. */
export function mdModeBar(key: string, rerender: () => void): HTMLElement {
  const mode = mdMode(key);
  const button = (id: MdMode, label: string): HTMLElement => el("button", {
    type: "button",
    text: label,
    "aria-pressed": String(mode === id),
    "data-focus": `md-mode:${key}:${id}`,
    onclick: () => {
      if (mdMode(key) === id) return;
      setMdMode(key, id);
      rerender();
    },
  });
  return el("div", { class: "tabs md-modes", role: "group", "aria-label": "Markdown view" },
    button("preview", "Preview"),
    button("source", "Markdown"));
}

function rewriteLinks(root: HTMLElement, resolveHref: (href: string) => string | null): void {
  for (const node of root.querySelectorAll("a")) {
    const href = node.getAttribute("href") ?? "";
    if (/^https?:\/\//i.test(href)) continue;
    const next = resolveHref(href);
    if (next) {
      node.setAttribute("href", next);
      node.removeAttribute("target");
      node.removeAttribute("rel");
    } else {
      node.replaceWith(...node.childNodes);
    }
  }
}

/** Rendered Markdown, with job-file verdict lines as a strip when asked. */
export function mdPreview(text: string, opts: { focus?: string; extra?: string; headerStrip?: boolean; resolveHref?: (href: string) => string | null } = {}): HTMLElement {
  const split = opts.headerStrip ? splitHeader(text) : { header: [] as string[], body: text };
  const strip = split.header.length
    ? el("div", { class: "fv-head" }, split.header.map((line) => el("span", { text: line })))
    : null;
  const body = el("div", {
    class: `file md md-preview${opts.extra ? ` ${opts.extra}` : ""}`,
    tabindex: 0,
    "data-focus": opts.focus ?? null,
  }, strip, renderMarkdown(split.body, el));
  if (opts.resolveHref) rewriteLinks(body, opts.resolveHref);
  return body;
}

/** Resolve a relative Markdown href against `fromPath`. Returns a posix path, or null. */
export function resolveRelPath(fromPath: string, href: string): string | null {
  const cut = href.split("#")[0]?.split("?")[0] ?? "";
  if (!cut || cut.startsWith("#")) return null;
  const start = cut.startsWith("/") ? [] : fromPath.split("/").slice(0, -1);
  const out: string[] = [...start];
  for (const part of cut.replace(/^\//, "").split("/")) {
    if (!part || part === ".") continue;
    if (part === "..") {
      if (!out.length) return null;
      out.pop();
    } else out.push(part);
  }
  return out.join("/") || null;
}
