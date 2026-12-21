// Bundles: each bundle of the home with its projects, its pipes and its connections.
//
// A plain table, read from /api/v1/bundles. A connection links to Settings → Connections, and one that is not
// saved is shown as a problem: a job of the bundle's projects is refused rather than run on another connection.
import { el } from "../lib/dom";

type Role = { role: string; conn_id: string; exists: boolean | null };
type BundlePipe = { name: string; description: string; file: string; extends: string | null };
type Bundle = {
  name: string;
  description: string;
  file: string;
  connections: Role[];
  default_pipe: string | null;
  projects: { name: string; repo: string }[];
  pipes: BundlePipe[];
  pipe_problems: string[];
};
type Listing = { bundles: Bundle[]; problems: string[] };

const state: { listing: Listing | null; loading: boolean; loadError: string } = { listing: null, loading: false, loadError: "" };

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
      ? el("span", { class: "pill st-failed proj-pill", title: bundle.pipe_problems.join("\n") }, el("i", { class: "dot" }), `${bundle.pipe_problems.length} pipe problem${bundle.pipe_problems.length === 1 ? "" : "s"}`)
      : null);
}

function table(listing: Listing): HTMLElement {
  return el("div", { class: "scroll" }, el("table", { class: "proj-table" },
    el("thead", {}, el("tr", {}, ["Bundle", "Projects", "Pipes", "Connections"].map((t) => el("th", { scope: "col", text: t })))),
    el("tbody", {}, listing.bundles.map((bundle) => el("tr", {},
      el("td", {}, el("div", { class: "proj-name", text: bundle.name }),
        bundle.description ? el("div", { class: "dim", text: bundle.description }) : null,
        el("div", { class: "dim mono", text: bundle.file })),
      el("td", {}, bundle.projects.map((p) => el("div", {},
        el("a", { class: "mono plink", href: "#/projects", title: p.repo, text: p.name })))),
      el("td", {}, pipesCell(bundle)),
      el("td", {}, connectionCell(bundle)))))));
}

/** The Bundles view. `rerender` draws the page again once the listing has loaded. */
export function bundlesView(rerender: () => void): HTMLElement[] {
  if (!state.listing && !state.loading && !state.loadError) void load(rerender);
  const listing = state.listing;
  const intro = [
    el("h1", { text: "Bundles" }),
    el("p", { class: "sub" }, "Projects that run together with the pipes and connections they share. Add one as ",
      el("code", { text: "bundles/<name>/bundle.yaml" }), " in the home repository."),
  ];
  if (state.loadError) return [...intro, el("p", { class: "error", text: `Could not load bundles: ${state.loadError}` })];
  if (!listing) return [...intro, el("p", { class: "dim", text: "Loading…" })];
  const problems = listing.problems.length
    ? el("div", { class: "panel proj-problems" }, el("h3", { text: `${listing.problems.length} problem${listing.problems.length === 1 ? "" : "s"} in the bundles` }),
      el("ul", { class: "problems" }, listing.problems.map((p) => el("li", { class: "mono wrap", text: p }))))
    : null;
  const body = listing.bundles.length
    ? el("div", { class: "panel" }, table(listing))
    : el("div", { class: "notice", text: "No bundles yet. Add a folder to bundles/ in the home repository." });
  return [...intro, problems, body].filter((n): n is HTMLElement => n !== null);
}
