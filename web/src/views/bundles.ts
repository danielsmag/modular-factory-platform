// Bundles: each bundle of the home with its projects, its pipes and its connections.
//
// Read from /api/v1/bundles. The page has three places, told by the hash:
//   #/bundles                      a table of every bundle
//   #/bundles/<name>               one bundle: its properties, projects, connections and pipes
//   #/bundles/<name>/trackers      the same bundle's Trackers tab
//   #/bundles/<name>/file/<path>   one file of the bundle's folder
// Every table sits in a box with its bar on top, as in Lens: the title and count on the left, a search box and
// filter dropdowns on the right. A bundle's page has two tabs at the top, Overview and Trackers; the Trackers tab is
// the dashboard's board for that bundle's projects only (the dashboard hands it over as `options.trackers`).
// The second sidebar shows each bundle's folder as a tree, so a file is one click away. A connection links to
// Settings → Connections, and one that is not saved is shown as a problem: a job of the bundle's projects is
// refused rather than run on another connection.
import { codeView, isYaml } from "../lib/code";
import { el } from "../lib/dom";
import { fileTree } from "../lib/file-tree";
import { isMarkdown, mdMode, mdModeBar, mdPreview } from "../lib/markdown-view";
import { tableBox } from "../lib/table-box";

type Role = { role: string; conn_id: string; exists: boolean | null };
type BundlePipe = { name: string; description: string; file: string; extends: string | null };
type BundleFile = { path: string; size: number };
type Bundle = {
  name: string;
  description: string;
  file: string;
  folder: string;
  files: BundleFile[];
  connections: Role[];
  default_pipe: string | null;
  projects: { name: string; repo: string; team: string; team_members: string[] }[];
  pipes: BundlePipe[];
  pipe_problems: string[];
};
type Listing = { bundles: Bundle[]; problems: string[] };

export type BundleTab = "overview" | "trackers";

export type BundleRoute =
  | { kind: "list" }
  | { kind: "bundle"; name: string; tab: BundleTab }
  | { kind: "file"; name: string; path: string };

export type BundleOptions = {
  rerender: () => void;
  /** The Trackers tab for the bundle whose page is open: the dashboard's board, for that bundle's projects.
   * What follows its first node (an open issue or job's drawer) goes last. */
  trackers: () => HTMLElement[];
  /** Whether the files sidebar is closed, and how to open it. */
  filesClosed: boolean;
  openFiles: () => void;
};

const state: { listing: Listing | null; loading: boolean; loadError: string } = { listing: null, loading: false, loadError: "" };

const enc = encodeURIComponent;
const pathEnc = (path: string): string => path.split("/").map(enc).join("/");
const bundleHref = (name: string, tab: BundleTab = "overview"): string => `#/bundles/${enc(name)}${tab === "trackers" ? "/trackers" : ""}`;
const fileHref = (name: string, path: string): string => `#/bundles/${enc(name)}/file/${pathEnc(path)}`;
const rawUrl = (name: string, path: string): string => `/api/v1/bundles/${enc(name)}/files/${pathEnc(path)}`;

/** Where in the Bundles view a hash points. */
export function bundleRoute(hash: string): BundleRoute {
  const parts = hash.replace(/^#\/?/, "").split("/").filter((p) => p.length).map((p) => {
    try { return decodeURIComponent(p); } catch { return p; }
  });
  if (parts[0] !== "bundles" || parts.length < 2) return { kind: "list" };
  if (parts[2] === "file" && parts.length > 3) return { kind: "file", name: parts[1], path: parts.slice(3).join("/") };
  return { kind: "bundle", name: parts[1], tab: parts[2] === "trackers" ? "trackers" : "overview" };
}

async function load(rerender: () => void): Promise<void> {
  state.loading = true;
  try {
    const res = await fetch("/api/v1/bundles", { cache: "no-store" });
    if (!res.ok) throw new Error(`GET /api/v1/bundles answered ${res.status}`);
    state.listing = (await res.json()) as Listing;
    state.loadError = "";
  } catch (error) {
    state.loadError = error instanceof Error ? error.message : String(error);
  } finally {
    state.loading = false;
    rerender();
  }
}

/** Read again, so a bundle edited in the home shows on an open page without a reload. */
export function refreshBundles(rerender: () => void): void {
  if (!state.loading) void load(rerender);
}

function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}
function sizeText(n: number): string {
  return n < 1024 ? `${n} B` : `${(n / 1024).toFixed(1).replace(/\.0$/, "")} KB`;
}

// ---- the second sidebar ----
/** The second sidebar: each bundle's folder as a tree from its root, with a close button. */
export function bundlesSidebar(route: BundleRoute, close: () => void): HTMLElement[] {
  const bundles = state.listing?.bundles ?? [];
  const blocks = bundles.map((bundle) => el("div", { class: "ftree-project" },
    el("a", {
      class: "ftree-row ftree-bundle", href: bundleHref(bundle.name), title: `${bundle.folder}/`,
      "aria-current": route.kind === "bundle" && route.name === bundle.name ? "page" : null, "data-focus": `ftree:bundle:${bundle.name}`,
    }, el("span", { class: "mono", text: bundle.name })),
    bundle.files.length ? fileTree(bundle.files.map((file) => ({
      path: file.path,
      href: fileHref(bundle.name, file.path),
      current: route.kind === "file" && route.name === bundle.name && route.path === file.path,
      title: `${bundle.folder}/${file.path}`,
      focus: `ftree:${bundle.name}:${file.path}`,
    })), `bundle:${bundle.name}`) : el("p", { class: "dim ftree-note", text: "No files." })));
  return [
    el("div", { class: "side2-head" },
      el("span", { class: "side2-title", text: "Bundles" }),
      el("button", {
        type: "button", class: "side2-close", "aria-label": "Close files", title: "Close files", "data-focus": "files-close", onclick: close,
      }, el("span", { "aria-hidden": "true", text: "×" }))),
    el("a", { class: "ftree-row ftree-all", href: "#/bundles", "aria-current": route.kind === "list" ? "page" : null, "data-focus": "ftree:all" }, "All bundles"),
    ...(blocks.length ? blocks : [el("p", { class: "dim ftree-note", text: state.listing ? "No bundles yet." : "Loading…" })]),
  ];
}

// ---- the table ----
function connectionCell(bundle: Bundle): HTMLElement {
  if (!bundle.connections.length) return el("span", { class: "dim", text: "default ids" });
  return el("div", {}, bundle.connections.map((c) => el("div", {},
    el("span", { class: "dim", text: `${c.role} ` }),
    el("a", { class: "mono plink", href: "#/config/connections", text: c.conn_id }),
    c.exists === false ? el("span", { class: "pill st-failed proj-pill", title: "No connection has this id: the bundle's jobs are refused" }, el("i", { class: "dot" }), "missing") : null)));
}

function pipesCell(bundle: Bundle): HTMLElement {
  const names = bundle.pipes.map((p) => p.name);
  return el("div", {},
    names.length ? names.map((name) => el("div", { class: "mono" },
      name, name === bundle.default_pipe ? el("span", { class: "chip pchip", text: "default" }) : null)) : el("span", { class: "dim", text: "none" }),
    bundle.default_pipe && !names.includes(bundle.default_pipe)
      ? el("div", { class: "dim" }, "default: ", el("span", { class: "mono", text: bundle.default_pipe })) : null,
    bundle.pipe_problems.length
      ? el("span", { class: "pill st-failed proj-pill", title: bundle.pipe_problems.join("\n") }, el("i", { class: "dot" }), plural(bundle.pipe_problems.length, "pipe problem"))
      : null);
}

function problemCount(bundle: Bundle): number {
  return bundle.pipe_problems.length + bundle.connections.filter((c) => c.exists === false).length;
}

function table(bundles: Bundle[]): HTMLElement {
  return el("div", { class: "scroll" }, el("table", { class: "proj-table" },
    el("thead", {}, el("tr", {}, ["Bundle", "Projects", "Pipes", "Connections"].map((t) => el("th", { scope: "col", text: t })))),
    el("tbody", {}, bundles.map((bundle) => el("tr", {},
      el("td", {}, el("a", { class: "proj-name plink", href: bundleHref(bundle.name), text: bundle.name }),
        bundle.description ? el("div", { class: "dim", text: bundle.description }) : null,
        el("div", { class: "dim mono", text: bundle.file })),
      el("td", {}, bundle.projects.map((p) => el("div", {},
        el("a", { class: "mono plink", href: "#/projects", title: p.repo, text: p.name })))),
      el("td", {}, pipesCell(bundle)),
      el("td", {}, connectionCell(bundle)))))));
}

function listBox(listing: Listing, options: BundleOptions): HTMLElement {
  return tableBox<Bundle>({
    id: "bundles", title: "Bundles", items: listing.bundles, rerender: options.rerender,
    empty: "No bundles yet. Add a folder to bundles/ in the home repository.",
    text: (b) => [b.name, b.description, b.file, b.default_pipe ?? "", ...b.projects.flatMap((p) => [p.name, p.repo]),
      ...b.pipes.map((p) => p.name), ...b.connections.flatMap((c) => [c.role, c.conn_id])].join(" "),
    picks: [
      { key: "project", label: "Project", all: "All projects", values: (b) => b.projects.map((p) => p.name) },
      { key: "pipe", label: "Pipe", all: "All pipes", values: (b) => b.pipes.map((p) => p.name) },
      { key: "connection", label: "Connection", all: "All connections", values: (b) => b.connections.map((c) => c.conn_id) },
      { key: "state", label: "State", all: "Any state", values: (b) => [problemCount(b) ? "with problems" : "healthy"] },
    ],
    table,
  });
}

// ---- one bundle ----
function filesButton(options: BundleOptions): HTMLElement | null {
  if (!options.filesClosed) return null;
  return el("button", { type: "button", class: "btn", "data-focus": "files-open", text: "Show files", onclick: options.openFiles });
}

function section(title: string, count: number | null, ...kids: (Node | null)[]): HTMLElement {
  return el("section", { class: "panel flush tbox", "aria-label": title },
    el("div", { class: "tbox-bar" },
      el("h3", { class: "tbox-title" }, title, count === null ? null : el("span", { class: "dim bundle-count", text: String(count) }))),
    el("div", { class: "tbox-pad" }, ...kids));
}

function relative(bundle: Bundle, file: string): string {
  return file.startsWith(`${bundle.folder}/`) ? file.slice(bundle.folder.length + 1) : file;
}

function propertiesPanel(bundle: Bundle): HTMLElement {
  const own = relative(bundle, bundle.file);
  const rows: [string, Node | string][] = [
    ["Name", el("span", { class: "mono", text: bundle.name })],
    ["Description", bundle.description || el("span", { class: "dim", text: "none" })],
    ["Folder", el("span", { class: "mono", text: `${bundle.folder}/` })],
    ["Definition", bundle.files.some((f) => f.path === own)
      ? el("a", { class: "mono plink", href: fileHref(bundle.name, own), text: bundle.file })
      : el("span", { class: "mono", text: bundle.file })],
    ["Default pipe", bundle.default_pipe ? el("span", { class: "mono", text: bundle.default_pipe }) : el("span", { class: "dim", text: "default" })],
    ["Contents", `${plural(bundle.projects.length, "project")} · ${plural(bundle.pipes.length, "pipe")} · ${plural(bundle.connections.length, "connection")} · ${plural(bundle.files.length, "file")}`],
  ];
  return section("Properties", null, el("dl", { class: "kv bundle-kv" }, rows.flatMap(([key, value]) => [el("dt", { text: key }), el("dd", {}, value)])));
}

function projectsPanel(bundle: Bundle, options: BundleOptions): HTMLElement {
  return tableBox({
    id: `bundle:${bundle.name}:projects`, title: "Projects", items: bundle.projects, rerender: options.rerender,
    empty: "No projects.", text: (p) => `${p.name} ${p.repo} ${p.team} ${p.team_members.join(" ")}`,
    table: (shown) => el("div", { class: "scroll" }, el("table", { class: "proj-table" },
      el("thead", {}, el("tr", {}, ["Project", "Repository", "Team"].map((t) => el("th", { scope: "col", text: t })))),
      el("tbody", {}, shown.map((p) => el("tr", {},
        el("td", {}, el("a", { class: "mono plink", href: "#/projects", text: p.name })),
        el("td", { class: "mono", text: p.repo }),
        el("td", {},
          el("span", { class: "mono", text: p.team || "-" }),
          p.team_members.length ? el("div", { class: "dim proj-note", text: p.team_members.join(", ") }) : null)))))),
  });
}

function connectionsPanel(bundle: Bundle, options: BundleOptions): HTMLElement {
  const stateOf = (c: Role): string => (c.exists === false ? "missing" : c.exists === true ? "saved" : "unknown");
  return tableBox<Role>({
    id: `bundle:${bundle.name}:connections`, title: "Connections", items: bundle.connections, rerender: options.rerender,
    empty: "None named: the projects use the default ids (github_default, <provider>_default).",
    text: (c) => `${c.role} ${c.conn_id}`,
    picks: [{ key: "status", label: "Status", all: "Any status", values: (c) => [stateOf(c)] }],
    table: (shown) => el("div", { class: "scroll" }, el("table", { class: "proj-table" },
      el("thead", {}, el("tr", {}, ["Role", "Connection", "Status"].map((t) => el("th", { scope: "col", text: t })))),
      el("tbody", {}, shown.map((c) => el("tr", {},
        el("td", { class: "mono", text: c.role }),
        el("td", {}, el("a", { class: "mono plink", href: "#/config/connections", text: c.conn_id })),
        el("td", {}, c.exists === false
          ? el("span", { class: "pill st-failed proj-pill tbox-pill", title: "No connection has this id: the bundle's jobs are refused" }, el("i", { class: "dot" }), "missing")
          : c.exists === true ? el("span", { class: "pill st-success proj-pill tbox-pill" }, el("i", { class: "dot" }), "saved") : el("span", { class: "dim", text: "unknown" }))))))),
  });
}

function pipesPanel(bundle: Bundle, options: BundleOptions): HTMLElement {
  const box = tableBox<BundlePipe>({
    id: `bundle:${bundle.name}:pipes`, title: "Pipes", items: bundle.pipes, rerender: options.rerender,
    empty: "None. Add YAML or Python files to pipes/ in the bundle's folder.",
    text: (p) => `${p.name} ${p.description} ${p.extends ?? ""} ${p.file}`,
    picks: [{ key: "extends", label: "Extends", all: "Any parent", values: (p) => (p.extends ? [p.extends] : []) }],
    table: (shown) => el("div", { class: "scroll" }, el("table", { class: "proj-table" },
      el("thead", {}, el("tr", {}, ["Pipe", "Extends", "File"].map((t) => el("th", { scope: "col", text: t })))),
      el("tbody", {}, shown.map((pipe) => {
        const path = relative(bundle, pipe.file);
        return el("tr", {},
          el("td", {}, el("span", { class: "mono", text: pipe.name }),
            pipe.name === bundle.default_pipe ? el("span", { class: "chip pchip", text: "default" }) : null,
            pipe.description ? el("div", { class: "dim", text: pipe.description }) : null),
          el("td", { class: "mono", text: pipe.extends ?? "-" }),
          el("td", {}, el("a", { class: "mono plink", href: fileHref(bundle.name, path), text: path })));
      })))),
  });
  if (!bundle.default_pipe || bundle.pipes.some((p) => p.name === bundle.default_pipe)) return box;
  return el("div", {}, box,
    el("p", { class: "dim tbox-after" }, "Default pipe ", el("span", { class: "mono", text: bundle.default_pipe }), " is not one of these: it is the built-in or a repository's."));
}

function problemsPanel(bundle: Bundle): HTMLElement | null {
  if (!bundle.pipe_problems.length) return null;
  return el("div", { class: "panel proj-problems bundle-section" }, el("h3", { text: plural(bundle.pipe_problems.length, "problem") + " in the pipes" }),
    el("ul", { class: "problems" }, bundle.pipe_problems.map((m) => el("li", { class: "mono wrap", text: m }))));
}

function tabBar(bundle: Bundle, active: BundleTab): HTMLElement {
  const tab = (id: BundleTab, label: string): HTMLElement => el("button", {
    type: "button", role: "tab", "aria-selected": String(active === id), "aria-pressed": String(active === id),
    "data-focus": `bundletab:${id}`, onclick: () => { location.hash = bundleHref(bundle.name, id); },
  }, label);
  return el("div", { class: "tabs jobtabs", role: "tablist", "aria-label": "Bundle" }, tab("overview", "Overview"), tab("trackers", "Trackers"));
}

function bundleView(bundle: Bundle, tab: BundleTab, options: BundleOptions): HTMLElement[] {
  const head = [
    el("div", { class: "crumbs" }, el("a", { href: "#/bundles", text: "Bundles" }), " / ", el("span", { class: "mono", text: bundle.name })),
    el("div", { class: "head" },
      el("div", {}, el("h1", { text: bundle.name }),
        bundle.description ? el("p", { class: "sub", text: bundle.description }) : null),
      el("div", { class: "pipe-actions" }, filesButton(options))),
    tabBar(bundle, tab),
  ];
  const body = tab === "trackers"
    ? options.trackers()
    : [problemsPanel(bundle), propertiesPanel(bundle), projectsPanel(bundle, options), connectionsPanel(bundle, options), pipesPanel(bundle, options)];
  return [...head, ...body].filter((n): n is HTMLElement => n !== null);
}

// ---- one file ----
type Text = { status: "loading" | "ok" | "error"; text: string };
const loaded = new Map<string, Text>();
const pending = new Set<string>();

/** A file's text. It is read again when its size changes, so an edit in the home shows without a reload. */
function fileText(bundle: Bundle, file: BundleFile, rerender: () => void): Text {
  const key = `${bundle.name}/${file.path}:${file.size}`;
  const have = loaded.get(key);
  if (have) return have;
  if (!pending.has(key)) {
    pending.add(key);
    void fetch(rawUrl(bundle.name, file.path), { cache: "no-store" })
      .then(async (res): Promise<Text> => (res.ok ? { status: "ok", text: await res.text() } : { status: "error", text: `Could not load ${file.path} (${res.status}).` }))
      .catch((): Text => ({ status: "error", text: `Could not load ${file.path}.` }))
      .then((done) => { pending.delete(key); loaded.set(key, done); rerender(); });
  }
  return { status: "loading", text: "" };
}

function fileView(bundle: Bundle, path: string, options: BundleOptions): HTMLElement[] {
  const crumbs = el("div", { class: "crumbs" },
    el("a", { href: "#/bundles", text: "Bundles" }), " / ", el("a", { class: "mono", href: bundleHref(bundle.name), text: bundle.name }), " / ", el("span", { class: "mono", text: path }));
  const entry = bundle.files.find((f) => f.path === path);
  if (!entry) return [crumbs, el("div", { class: "notice", text: `Bundle ${bundle.name} has no file ${path}.` })];
  const text = fileText(bundle, entry, options.rerender);
  const lines = text.status === "ok" ? text.text.replace(/\n$/, "").split("\n").length : 0;
  const md = isMarkdown(path);
  const modeKey = `bundle:${bundle.name}:${path}`;
  const body = text.status !== "ok"
    ? el("p", { class: text.status === "error" ? "error code-msg" : "dim code-msg", text: text.status === "error" ? text.text : "Loading…" })
    : md && mdMode(modeKey) === "preview"
      ? mdPreview(text.text, { focus: "filecode", resolveHref: () => null })
      : codeView(text.text, { yaml: isYaml(path), focus: "filecode" });
  return [
    crumbs,
    el("div", { class: "head" },
      el("div", {}, el("h1", { class: "mono", text: path.split("/").pop() ?? path }),
        el("p", { class: "sub mono", text: [`${bundle.folder}/${path}`, sizeText(entry.size), lines ? plural(lines, "line") : ""].filter(Boolean).join(" · ") })),
      el("div", { class: "pipe-actions" },
        filesButton(options),
        md ? mdModeBar(modeKey, options.rerender) : null,
        el("a", { class: "btn", href: rawUrl(bundle.name, path), target: "_blank", rel: "noopener noreferrer", text: "Raw" }))),
    el("div", { class: "panel flush code-panel file-pane" }, body),
  ];
}

/** The Bundles view for the route. `rerender` draws the page again once the listing has loaded. */
export function bundlesView(route: BundleRoute, options: BundleOptions): HTMLElement[] {
  if (!state.listing && !state.loading && !state.loadError) void load(options.rerender);
  const listing = state.listing;
  if (state.loadError && !listing) return [el("h1", { text: "Bundles" }), el("p", { class: "error", text: `Could not load bundles: ${state.loadError}` })];
  if (!listing) return [el("h1", { text: "Bundles" }), el("p", { class: "dim", text: "Loading…" })];
  if (route.kind !== "list") {
    const bundle = listing.bundles.find((b) => b.name === route.name);
    if (!bundle) {
      return [el("div", { class: "crumbs" }, el("a", { href: "#/bundles", text: "Bundles" })),
        el("div", { class: "notice", text: `There is no bundle ${route.name}.` })];
    }
    return route.kind === "bundle" ? bundleView(bundle, route.tab, options) : fileView(bundle, route.path, options);
  }
  const intro = [
    el("div", { class: "head" },
      el("div", {}, el("h1", { text: "Bundles" }),
        el("p", { class: "sub" }, "Projects that run together with the pipes and connections they share. Add one as ",
          el("code", { text: "bundles/<name>/bundle.yaml" }), " in the home repository.")),
      el("div", { class: "pipe-actions" }, filesButton(options))),
  ];
  const problems: HTMLElement | null = listing.problems.length
    ? el("div", { class: "panel proj-problems" }, el("h3", { text: `${plural(listing.problems.length, "problem")} in the bundles` }),
      el("ul", { class: "problems" }, listing.problems.map((p) => el("li", { class: "mono wrap", text: p }))))
    : null;
  return [...intro, problems, listBox(listing, options)].filter((n): n is HTMLElement => n !== null);
}
