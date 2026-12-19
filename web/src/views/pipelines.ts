// Pipelines: a table of every pipe, a page per pipe (its setup, its DAG, its steps, YAML and problems),
// and the project's factory/ folder as a file tree in a second sidebar, each file shown as it is.
//
// Routes: #/pipeline, #/pipeline/<project>/pipe/<name>, #/pipeline/<project>/file/<path>.
import { codeView, isYaml, yamlView } from "../lib/code";
import { dagLegend, dagView } from "../lib/dag";
import { el } from "../lib/dom";
import { isMarkdown, mdMode, mdModeBar, mdPreview, resolveRelPath } from "../lib/markdown-view";

type Edge = { outcome: string; to: string; max: number | null };
type Step = { name: string; type: string; enabled?: boolean; skip?: string | null; who?: unknown; edges?: Edge[] };
type Graph = { start: string; escalate_to: string; end_states: string[]; steps: Step[] };
type Pipe = { name: string; description: string; file: string; extends: string | null; start: string; escalate_to: string; steps: number; yaml: string; graph: Graph | null };
type PipeFile = { path: string; format: string; names: string[]; errors: string[] };
type Pipes = { folder: string; default: string | null; pipelines: Pipe[]; files: PipeFile[]; problems: string[] };
type FileEntry = { path: string; size: number };
export type PipelineProject = {
  id: string;
  name?: string;
  error?: string | null;
  commit?: string;
  repo?: string;
  url?: string;
  pipelines?: Pipes | null;
  files?: FileEntry[];
};
export type PipelineRoute =
  | { kind: "list" }
  | { kind: "pipe"; project: string; name: string }
  | { kind: "file"; project: string; path: string };
type ViewOptions = {
  query: string;
  /** The jobs of a pipe, or of one of its steps. */
  jobCount: (project: string, pipe: string, step?: string) => number;
  label: (project: PipelineProject) => string;
  rerender: () => void;
  /** Whether the files sidebar is closed, and how to open it. */
  filesClosed: boolean;
  openFiles: () => void;
};
type SideOptions = { label: (project: PipelineProject) => string; close: () => void };

const enc = encodeURIComponent;
const pipeHref = (project: string, name: string): string => `#/pipeline/${enc(project)}/pipe/${enc(name)}`;
const fileHref = (project: string, path: string): string => `#/pipeline/${enc(project)}/file/${path.split("/").map(enc).join("/")}`;
const rawUrl = (project: string, path: string): string => `/projects/${enc(project)}/files/${path.split("/").map(enc).join("/")}`;

/** Where in the Pipelines view a hash points. */
export function pipelineRoute(hash: string): PipelineRoute {
  const parts = hash.replace(/^#\/?/, "").split("/").filter((p) => p.length).map((p) => {
    try { return decodeURIComponent(p); } catch { return p; }
  });
  if (parts[0] !== "pipeline" || parts.length < 4) return { kind: "list" };
  if (parts[2] === "pipe") return { kind: "pipe", project: parts[1], name: parts.slice(3).join("/") };
  if (parts[2] === "file") return { kind: "file", project: parts[1], path: parts.slice(3).join("/") };
  return { kind: "list" };
}

// ---- data helpers ----
function pipesOf(project: PipelineProject): Pipe[] {
  return project.pipelines?.pipelines ?? [];
}
function problemsOf(project: PipelineProject, pipe: Pipe): string[] {
  return (project.pipelines?.problems ?? []).filter((m) => (pipe.file && m.startsWith(pipe.file)) || m.includes(`"${pipe.name}"`));
}
function enabledSteps(pipe: Pipe): number {
  return pipe.graph?.steps ? pipe.graph.steps.filter((s) => s.enabled !== false).length : pipe.steps;
}
function whoText(who: unknown): string {
  if (Array.isArray(who)) return who.join(", ");
  if (who && typeof who === "object") {
    return Object.entries(who as Record<string, unknown>).map(([kind, v]) => `${kind}: ${Array.isArray(v) ? v.join(", ") : String(v)}`).join(" · ");
  }
  return who ? String(who) : "";
}
function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}
function sizeText(n: number): string {
  return n < 1024 ? `${n} B` : `${(n / 1024).toFixed(1).replace(/\.0$/, "")} KB`;
}
function statusPill(problems: number, text?: string): HTMLElement {
  return problems
    ? el("span", { class: "pill st-failed" }, el("i", { class: "dot" }), text ?? plural(problems, "problem"))
    : el("span", { class: "pill st-success" }, el("i", { class: "dot" }), text ?? "valid");
}
function fileLink(project: string, path: string): HTMLElement {
  if (!path || path === "built-in") return el("span", { class: "dim mono", text: path || "-" });
  return el("a", { class: "mono plink", href: fileHref(project, path), text: path });
}
function filesButton(options: ViewOptions): HTMLElement | null {
  if (!options.filesClosed) return null;
  return el("button", { type: "button", class: "btn", "data-focus": "files-open", text: "Show files", onclick: options.openFiles });
}

// ---- the table of pipes ----
/** A pipe that loaded, or one a file declares that did not (a file that cannot be read declares none). */
type Row = { project: PipelineProject; name: string; file: string; pipe: Pipe | null; problems: string[] };

function rowsOf(project: PipelineProject): Row[] {
  const pipes = pipesOf(project);
  const rows: Row[] = pipes.map((pipe) => ({ project, name: pipe.name, file: pipe.file, pipe, problems: problemsOf(project, pipe) }));
  const all = project.pipelines?.problems ?? [];
  for (const file of project.pipelines?.files ?? []) {
    const ofFile = all.filter((m) => m.startsWith(file.path));
    const missing = file.names.filter((n) => !pipes.some((p) => p.name === n));
    missing.forEach((name) => rows.push({ project, name, file: file.path, pipe: null, problems: ofFile.filter((m) => m.includes(`"${name}"`)).concat(file.errors) }));
    if (!file.names.length && file.errors.length) {
      rows.push({ project, name: file.path.split("/").pop() ?? file.path, file: file.path, pipe: null, problems: file.errors });
    }
  }
  return rows;
}

function rowMatches(row: Row, query: string, label: string): boolean {
  const q = query.trim().toLowerCase();
  if (!q) return true;
  return [row.name, row.file, row.pipe?.description, label].some((t) => (t ?? "").toLowerCase().includes(q));
}

/** A problem without the file path it starts with, which the row already shows. */
function shortProblem(row: Row): string {
  const first = row.problems[0] ?? "Not loaded. See its file.";
  return first.startsWith(row.file + ": ") ? first.slice(row.file.length + 2) : first;
}

function listView(projects: PipelineProject[], options: ViewOptions): HTMLElement[] {
  const many = projects.length > 1;
  const rows: Row[] = projects.flatMap(rowsOf);
  const shown = rows.filter((row) => rowMatches(row, options.query, options.label(row.project)));
  const loaded = rows.filter((r) => r.pipe).length;
  const errors = projects.filter((p) => p.error).map((p) => el("p", { class: "error", text: `${options.label(p)}: ${p.error}` }));
  const open = (row: Row): void => {
    location.hash = row.pipe ? pipeHref(row.project.id, row.name) : fileHref(row.project.id, row.file);
  };
  const body = shown.map((row) => {
    const { project, pipe } = row;
    const key = `piperow:${project.id}:${row.file}:${row.name}`;
    return el("tr", {
      class: "link", tabindex: 0, "data-focus": key,
      onclick: (ev: Event) => { if (!(ev.target as HTMLElement).closest("a")) open(row); },
      onkeydown: (ev: KeyboardEvent) => { if (ev.key === "Enter") open(row); },
    },
      el("td", { class: "wrap" },
        pipe ? el("a", { class: "mono pname", href: pipeHref(project.id, row.name), text: row.name }) : el("span", { class: "mono pname", text: row.name }),
        pipe && project.pipelines?.default === pipe.name ? el("span", { class: "chip pchip", text: "default" }) : null,
        el("div", { class: pipe ? "dim" : "mono bad-text", title: pipe ? null : row.problems.join("\n"), text: pipe ? pipe.description || "No description" : shortProblem(row) })),
      many ? el("td", { class: "mono", text: options.label(project) }) : null,
      el("td", {}, fileLink(project.id, row.file)),
      el("td", { class: "mono dim", text: pipe ? pipe.extends ?? "-" : "-" }),
      el("td", { class: "mono", text: pipe ? String(enabledSteps(pipe)) : "-" }),
      el("td", { class: "mono dim", text: pipe ? `${pipe.start} → ${pipe.escalate_to}` : "-" }),
      el("td", { class: "mono dim", text: pipe ? String(options.jobCount(project.id, pipe.name) || "-") : "-" }),
      el("td", {}, pipe ? statusPill(row.problems.length) : statusPill(1, "not loaded")));
  });
  const head = ["Pipe", ...(many ? ["Project"] : []), "File", "Extends", "Steps", "Start → escalate", "Jobs", "Status"];
  return [
    el("div", { class: "head" },
      el("div", {}, el("h1", { text: "Pipelines" }),
        el("p", { class: "sub" }, `${plural(loaded, "pipe")}${many ? ` in ${projects.length} projects` : ""}. Each is a YAML or Python file in `,
          el("code", { text: "factory/pipes/" }), ". Pick one to see its setup and graph, or a file on the left to read it.")),
      filesButton(options)),
    ...errors,
    el("div", { class: "panel flush" }, shown.length
      ? el("div", { class: "scroll" }, el("table", { class: "jobs pipes-table" },
        el("thead", {}, el("tr", {}, head.map((t) => el("th", { scope: "col", text: t })))),
        el("tbody", {}, body)))
      : el("div", { class: "empty", text: rows.length ? "No pipe matches." : "No pipes yet." })),
  ];
}

// ---- one pipe: setup, DAG, then steps, YAML and problems ----
let pipeTab: "steps" | "yaml" | "problems" = "steps";

function stepTable(graph: Graph, count: (step: string) => number): HTMLElement {
  const rows = graph.steps.map((step) => {
    const off = step.enabled === false;
    return el("tr", {},
      el("td", { class: "mono", text: step.name }),
      el("td", {}, el("span", { class: "chip" + (off ? " off" : ""), text: step.type + (off ? " · off" : "") }),
        step.who ? el("div", { class: "dim step-who", text: whoText(step.who) }) : null),
      el("td", { class: "mono wrap" }, (step.edges ?? []).map((e) => el("div", { class: off && e.outcome !== step.skip ? "dim" : null },
        e.outcome, el("span", { class: "dim", text: " → " }), e.to, e.max !== null && e.max !== undefined ? el("span", { class: "dim", text: `  max ${e.max}` }) : null))),
      el("td", { class: "mono dim", text: String(count(step.name) || "-") }));
  });
  return el("div", { class: "scroll" }, el("table", {},
    el("thead", {}, el("tr", {}, ["Step", "Type", "Outcomes", "Jobs"].map((t) => el("th", { scope: "col", text: t })))),
    el("tbody", {}, rows)));
}

function pipeView(project: PipelineProject, name: string, options: ViewOptions): HTMLElement[] {
  const label = options.label(project);
  const crumbs = el("div", { class: "crumbs" }, el("a", { href: "#/pipeline", text: "Pipelines" }), ` / ${label} / `, el("span", { class: "mono", text: name }));
  const pipe = pipesOf(project).find((p) => p.name === name);
  if (!pipe) return [crumbs, el("div", { class: "notice", text: `${label} has no pipe named "${name}". It may have a problem: see the pipes table.` })];
  const problems = problemsOf(project, pipe);
  const isDefault = project.pipelines?.default === pipe.name;
  const graph = pipe.graph && Array.isArray(pipe.graph.steps) ? pipe.graph : null;
  const count = (step: string): number => options.jobCount(project.id, pipe.name, step);
  const kv = (k: string, v: Node | string): HTMLElement[] => [el("dt", { text: k }), el("dd", {}, v)];
  const setup = el("div", { class: "panel" }, el("h2", { text: "Setup" }),
    el("dl", { class: "kv pipe-kv" },
      kv("Project", el("span", { class: "mono", text: label })),
      project.url ? kv("Repository", el("a", { class: "mono plink", href: project.url, target: "_blank", rel: "noopener noreferrer", text: project.repo ?? project.url })) : [],
      kv("File", fileLink(project.id, pipe.file)),
      kv("Extends", el("span", { class: "mono", text: pipe.extends ?? "-" })),
      kv("Start", el("span", { class: "mono", text: pipe.start })),
      kv("Escalate to", el("span", { class: "mono", text: pipe.escalate_to })),
      kv("End states", el("span", { class: "mono", text: graph ? graph.end_states.join(", ") : "-" })),
      kv("Steps", `${enabledSteps(pipe)} on` + (graph && graph.steps.length !== enabledSteps(pipe) ? `, ${graph.steps.length - enabledSteps(pipe)} off` : "")),
      kv("Jobs", String(options.jobCount(project.id, pipe.name))),
      kv("Default", isDefault ? "yes: jobs run this pipe unless told otherwise" : "no")));
  const drawn = el("div", { class: "panel pipe-graph" }, el("h2", { text: "Graph" }),
    graph ? dagView(graph, { counts: count, zoomKey: `pipes:${project.id}:${pipe.name}`, label: `Pipe ${pipe.name}` }) : el("div", { class: "notice", text: "This pipe could not be drawn." }),
    graph ? dagLegend(false) : null);
  const tab = (id: typeof pipeTab, text: string): HTMLElement => el("button", {
    type: "button", role: "tab", "aria-selected": String(pipeTab === id), "aria-pressed": String(pipeTab === id), "data-focus": `pipetab:${id}`, text,
    onclick: () => { pipeTab = id; options.rerender(); },
  });
  const body = pipeTab === "yaml"
    ? (pipe.yaml ? yamlView(pipe.yaml) : el("p", { class: "dim", text: "No YAML for this pipe." }))
    : pipeTab === "problems"
      ? (problems.length ? el("ul", { class: "problems" }, problems.map((m) => el("li", { class: "mono wrap", text: m }))) : el("p", { class: "good", text: "No problems. The file matches the schema and the graph is sound." }))
      : graph ? stepTable(graph, count) : el("p", { class: "dim", text: "No steps to show." });
  return [
    crumbs,
    el("div", { class: "head" },
      el("div", {},
        el("div", { class: "pipe-title" }, el("h1", { class: "mono", text: pipe.name }),
          isDefault ? el("span", { class: "chip pchip", text: "default" }) : null, statusPill(problems.length)),
        el("p", { class: "sub", text: pipe.description || "No description." })),
      filesButton(options)),
    el("div", { class: "pipe-top" }, setup, drawn),
    el("div", { class: "panel" },
      el("div", { class: "head pipe-tabs-head" },
        el("div", { class: "tabs", role: "tablist", "aria-label": "Pipe" }, tab("steps", "Steps"), tab("yaml", "YAML"), tab("problems", "Problems" + (problems.length ? ` (${problems.length})` : ""))),
        pipeTab === "yaml" ? el("span", { class: "dim", text: pipe.extends ? `With ${pipe.extends} merged in` : "As loaded" }) : null),
      body),
  ];
}

// ---- one file, as it is ----
type Loaded = { status: "loading" | "ok" | "error"; text: string };
const loaded = new Map<string, Loaded>();

function fileText(project: PipelineProject, entry: FileEntry, rerender: () => void): Loaded {
  const key = [project.id, entry.path, project.commit ?? "", entry.size].join("\n");
  const found = loaded.get(key);
  if (found) return found;
  if (loaded.size > 40) loaded.clear();
  const pending: Loaded = { status: "loading", text: "" };
  loaded.set(key, pending);
  void fetch(rawUrl(project.id, entry.path), { cache: "no-store" })
    .then(async (res) => (res.ok ? { status: "ok" as const, text: await res.text() } : { status: "error" as const, text: `Could not load ${entry.path} (${res.status}).` }))
    .catch(() => ({ status: "error" as const, text: `Could not load ${entry.path}.` }))
    .then((done) => { loaded.set(key, done); rerender(); });
  return pending;
}

function fileView(project: PipelineProject, path: string, options: ViewOptions): HTMLElement[] {
  const label = options.label(project);
  const crumbs = el("div", { class: "crumbs" }, el("a", { href: "#/pipeline", text: "Pipelines" }), ` / ${label} / `, el("span", { class: "mono", text: path }));
  const entry = (project.files ?? []).find((f) => f.path === path);
  if (!entry) return [crumbs, el("div", { class: "notice", text: `${label} has no file ${path}.` })];
  const text = fileText(project, entry, options.rerender);
  const report = (project.pipelines?.files ?? []).find((f) => f.path === path);
  const lines = text.status === "ok" ? text.text.replace(/\n$/, "").split("\n").length : 0;
  const md = isMarkdown(path);
  const modeKey = `pipe:${project.id}:${path}`;
  const preview = md && mdMode(modeKey) === "preview";
  const known = new Set((project.files ?? []).map((f) => f.path));
  const body = text.status !== "ok"
    ? el("p", { class: text.status === "error" ? "error code-msg" : "dim code-msg", text: text.status === "error" ? text.text : "Loading…" })
    : preview
      ? mdPreview(text.text, {
        focus: "filecode",
        resolveHref: (href) => {
          const next = resolveRelPath(path, href);
          return next && known.has(next) ? fileHref(project.id, next) : null;
        },
      })
      : codeView(text.text, { yaml: isYaml(path), focus: "filecode" });
  return [
    crumbs,
    el("div", { class: "head" },
      el("div", {}, el("h1", { class: "mono", text: path.split("/").pop() ?? path }),
        el("p", { class: "sub mono", text: [path, sizeText(entry.size), lines ? plural(lines, "line") : ""].filter(Boolean).join(" · ") })),
      el("div", { class: "pipe-actions" },
        filesButton(options),
        md ? mdModeBar(modeKey, options.rerender) : null,
        el("a", { class: "btn", href: rawUrl(project.id, path), target: "_blank", rel: "noopener noreferrer", text: "Raw" }))),
    report && report.names.length ? el("p", { class: "sub" }, "Declares ", report.names.flatMap((n, i) => [
      i ? ", " : "",
      pipesOf(project).some((p) => p.name === n) ? el("a", { class: "mono plink", href: pipeHref(project.id, n), text: n }) : el("span", { class: "mono", text: n }),
    ]), ".") : null,
    report && report.errors.length ? el("div", { class: "panel proj-problems" }, el("h3", { text: plural(report.errors.length, "problem") + " in this file" }),
      el("ul", { class: "problems" }, report.errors.map((m) => el("li", { class: "mono wrap", text: m })))) : null,
    el("div", { class: "panel flush code-panel" }, body),
  ].filter((n) => n !== null);
}

/** The Pipelines view for the route: the table, one pipe, or one file. */
export function pipelinesView(projects: PipelineProject[], route: PipelineRoute, options: ViewOptions): HTMLElement[] {
  if (!projects.length) return [el("h1", { text: "Pipelines" }), el("p", { class: "kempty", text: "No projects yet." })];
  if (route.kind === "list") return listView(projects, options);
  const project = projects.find((p) => p.id === route.project);
  if (!project) {
    return [el("div", { class: "crumbs" }, el("a", { href: "#/pipeline", text: "Pipelines" })),
      el("div", { class: "notice", text: `No project "${route.project}" is shown. Pick it, or all, in the project filter at the top.` })];
  }
  return route.kind === "pipe" ? pipeView(project, route.name, options) : fileView(project, route.path, options);
}

// ---- the files sidebar ----
type Folder = { name: string; path: string; folders: Map<string, Folder>; files: FileEntry[] };
const folded = new Set<string>();

function tree(files: FileEntry[]): Folder {
  const root: Folder = { name: "", path: "", folders: new Map(), files: [] };
  for (const file of files) {
    const parts = file.path.split("/");
    let at = root;
    parts.slice(0, -1).forEach((part, i) => {
      let next = at.folders.get(part);
      if (!next) {
        next = { name: part, path: parts.slice(0, i + 1).join("/"), folders: new Map(), files: [] };
        at.folders.set(part, next);
      }
      at = next;
    });
    at.files.push(file);
  }
  return root;
}

function folderNode(project: PipelineProject, folder: Folder, depth: number, route: PipelineRoute, broken: Set<string>): HTMLElement {
  const key = `${project.id}:${folder.path}`;
  const details = el("details", { class: "ftree-folder", open: !folded.has(key) },
    el("summary", { class: "ftree-row", style: `--d:${depth}`, "data-focus": `ftree:${key}` },
      el("span", { class: "ftree-caret", "aria-hidden": "true" }), el("span", { class: "mono", text: folder.name + "/" })),
    [...folder.folders.values()].sort((a, b) => a.name.localeCompare(b.name)).map((f) => folderNode(project, f, depth + 1, route, broken)),
    folder.files.map((file) => {
      const on = route.kind === "file" && route.project === project.id && route.path === file.path;
      return el("a", {
        class: "ftree-row ftree-file" + (broken.has(file.path) ? " bad" : ""), style: `--d:${depth + 1}`, href: fileHref(project.id, file.path),
        "aria-current": on ? "page" : null, "data-focus": `ftree:${project.id}:${file.path}`, title: file.path,
      }, el("span", { class: "mono", text: file.path.split("/").pop() ?? file.path }));
    }));
  details.addEventListener("toggle", () => {
    if (details.open) folded.delete(key);
    else folded.add(key);
  });
  return details;
}

/** The second sidebar: each shown project's factory/ folder as a tree, with a close button. */
export function filesSidebar(projects: PipelineProject[], route: PipelineRoute, options: SideOptions): HTMLElement[] {
  const many = projects.length > 1;
  const blocks = projects.map((project) => {
    const files = project.files ?? [];
    const problems = project.pipelines?.problems ?? [];
    const broken = new Set(files.map((f) => f.path).filter((path) => problems.some((m) => m.startsWith(path + ":"))));
    const root = tree(files);
    return el("div", { class: "ftree-project" },
      many ? el("div", { class: "ftree-group", text: options.label(project) }) : null,
      project.error && !files.length ? el("p", { class: "error ftree-note", text: project.error }) : null,
      files.length ? [...root.folders.values()].map((f) => folderNode(project, f, 0, route, broken))
        : el("p", { class: "dim ftree-note", text: "No factory/ folder." }));
  });
  return [
    el("div", { class: "side2-head" },
      el("span", { class: "side2-title", text: "Files" }),
      el("button", {
        type: "button", class: "side2-close", "aria-label": "Close files", title: "Close files", "data-focus": "files-close", onclick: options.close,
      }, el("span", { "aria-hidden": "true", text: "×" }))),
    el("a", { class: "ftree-row ftree-all", href: "#/pipeline", "aria-current": route.kind === "list" ? "page" : null, "data-focus": "ftree:all" }, "All pipes"),
    ...blocks,
  ];
}
