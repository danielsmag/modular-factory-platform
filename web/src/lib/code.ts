// A file's text with line numbers, as it is in the file. YAML gets light colouring (keys, comments,
// strings, outcomes); anything else is shown plain. Each line is built from text nodes, never markup.
import { el } from "./dom";

function yamlValue(text: string): HTMLElement {
  const hash = text.search(/\s#/);
  const value = hash >= 0 ? text.slice(0, hash) : text;
  const rest = hash >= 0 ? text.slice(hash) : "";
  const cls = /^\s*("|')/.test(value) ? "y-s" : /^\s*(true|false|\d+)\s*$/.test(value) ? "y-n" : /^\s*[{[]/.test(value) ? "y-f" : "y-v";
  return el("span", {}, el("span", { class: cls, text: value }), rest ? el("span", { class: "y-c", text: rest }) : null);
}

function yamlLine(line: string): (Node | string)[] {
  const comment = line.match(/^(\s*)(#.*)$/);
  if (comment) return [comment[1], el("span", { class: "y-c", text: comment[2] })];
  const m = line.match(/^(\s*-?\s*)([A-Za-z0-9_.-]+|"[^"]*")(:)(\s*)(.*)$/);
  if (!m) return [yamlValue(line)];
  const out: (Node | string)[] = [m[1], el("span", { class: /^[A-Z][A-Z0-9-]*$/.test(m[2]) ? "y-o" : "y-k", text: m[2] }), m[3], m[4]];
  if (m[5]) out.push(yamlValue(m[5]));
  return out;
}

export function isYaml(path: string): boolean {
  return /\.ya?ml$/i.test(path);
}

/** Numbered lines; `yaml` colours them as YAML. */
export function codeView(text: string, opts: { yaml?: boolean; focus?: string } = {}): HTMLElement {
  const lines = String(text || "").replace(/\n$/, "").split("\n");
  return el("pre", { class: "yaml", tabindex: 0, "data-focus": opts.focus ?? null }, lines.map((line, i) => el("span", { class: "y-line" },
    el("span", { class: "y-no", "aria-hidden": "true", text: String(i + 1) }),
    el("span", { class: "y-text" }, opts.yaml ? yamlLine(line) : line))));
}

/** A pipe's YAML, coloured. */
export function yamlView(text: string): HTMLElement {
  return codeView(text, { yaml: true });
}
