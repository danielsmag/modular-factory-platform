// Projects: the GitHub repositories the home follows, with their tags, org, teams and owners.
//
// Filters: within one kind any chosen value matches (tag a or
// tag b), and every kind chosen must match (a tag and an owner).
import { el } from "../lib/dom";

type Pipes = { pipelines?: { name: string }[]; problems?: string[] } | null;
export type ProjectRow = {
  id: string;
  name?: string;
  description?: string;
  repo?: string;
  org?: string;
  url?: string;
  branch?: string | null;
  commit?: string;
  tags?: string[];
  teams?: string[];
  team?: string;
  team_members?: string[];
  owners?: string[];
  subscription?: string;
  bundle?: string | null;
  error?: string | null;
  notice?: string | null;
  pipelines?: Pipes;
};
type Kind = "bundles" | "team" | "tags" | "orgs" | "teams" | "owners";
type Options = { choose: (id: string) => void; rerender: () => void };

const KINDS: { kind: Kind; label: string }[] = [
  { kind: "bundles", label: "Bundle" },
  { kind: "team", label: "Team" },
  { kind: "tags", label: "Tag" },
  { kind: "orgs", label: "Org" },
  { kind: "teams", label: "GitHub team" },
  { kind: "owners", label: "Owner" },
];

const filters: Record<Kind, Set<string>> & { query: string } = {
  bundles: new Set(),
  team: new Set(),
  tags: new Set(),
  orgs: new Set(),
  teams: new Set(),
  owners: new Set(),
  query: "",
};

function valuesOf(row: ProjectRow, kind: Kind): string[] {
  if (kind === "orgs") return row.org ? [row.org] : [];
  if (kind === "bundles") return row.bundle ? [row.bundle] : [];
  if (kind === "team") return row.team ? [row.team] : [];
  return row[kind] ?? [];
}

function lower(values: Iterable<string>): Set<string> {
  return new Set([...values].map((v) => v.toLowerCase())); // GitHub names ignore case
}

function matches(row: ProjectRow): boolean {
  for (const { kind } of KINDS) {
    const chosen = filters[kind];
    if (!chosen.size) continue;
    const have = lower(valuesOf(row, kind));
    if (![...lower(chosen)].some((v) => have.has(v))) return false;
  }
  const q = filters.query.trim().toLowerCase();
  if (!q) return true;
  return [row.id, row.name, row.repo, row.description].some((text) => (text ?? "").toLowerCase().includes(q));
}

function chip(text: string, cls = "chip"): HTMLElement {
  return el("span", { class: cls, text });
}

function filterBar(rows: ProjectRow[], rerender: () => void): HTMLElement | null {
  const groups = KINDS.map(({ kind, label }) => {
    const all = [...new Set(rows.flatMap((row) => valuesOf(row, kind)))].sort((a, b) => a.localeCompare(b));
    if (!all.length) return null;
    return el("div", { class: "proj-filter", role: "group", "aria-label": label },
      el("span", { class: "proj-filter-label", text: label }),
      el("div", { class: "filters" }, all.map((value) => el("button", {
        type: "button",
        "aria-pressed": String(filters[kind].has(value)),
        "data-focus": `projfilter:${kind}:${value}`,
        text: value,
        onclick: () => {
          if (filters[kind].has(value)) filters[kind].delete(value);
          else filters[kind].add(value);
          rerender();
        },
      }))));
  }).filter((group) => group !== null);
  const active = KINDS.some(({ kind }) => filters[kind].size) || filters.query.trim() !== "";
  return el("div", { class: "proj-filters" },
    el("input", {
      type: "search",
      class: "proj-search",
      placeholder: "Search projects",
      value: filters.query,
      "aria-label": "Search projects",
      "data-focus": "projsearch",
      oninput: (e: Event) => {
        filters.query = (e.target as HTMLInputElement).value;
        rerender();
      },
    }),
    groups,
    active ? el("button", {
      type: "button",
      class: "btn",
      text: "Clear filters",
      onclick: () => {
        for (const { kind } of KINDS) filters[kind].clear();
        filters.query = "";
        rerender();
      },
    }) : null);
}

function status(row: ProjectRow): HTMLElement {
  if (row.error) return el("span", { class: "error proj-inline", text: row.error });
  const problems = row.pipelines?.problems?.length ?? 0;
  return el("div", {},
    row.commit ? el("span", { class: "mono dim", title: row.commit, text: row.commit.slice(0, 7) }) : null,
    problems ? el("span", { class: "pill st-failed proj-pill" }, el("i", { class: "dot" }), `${problems} pipe problem${problems === 1 ? "" : "s"}`) : null,
    row.notice ? el("div", { class: "dim proj-note", text: row.notice }) : null);
}

/** A project with no team says which file gives it one: there is no form for it. */
function teamHint(file: string): HTMLElement {
  return el("div", { title: "Everyone sees a project with no team. With one, only its members and organization admins do. The ids are in Settings, Teams." },
    el("span", { class: "dim", text: "No team" }),
    el("div", { class: "dim proj-note team-hint" }, "Set ", el("code", { text: "team" }), " in ", el("code", {}, file.split("/").flatMap((part, at) => (at ? ["/", el("wbr", {}), part] : [part])))));
}

function table(rows: ProjectRow[], options: Options): HTMLElement {
  return el("div", { class: "scroll" }, el("table", { class: "proj-table" },
    el("thead", {}, el("tr", {}, ["Project", "Repository", "Team", "Tags", "GitHub teams", "Owners", "Pipes", "Status", ""].map((t) => el("th", { scope: "col", text: t })))),
    el("tbody", {}, rows.map((row) => el("tr", {},
      el("td", {}, el("div", { class: "proj-name", text: row.name ?? row.id }), row.bundle ? el("div", { class: "dim mono", text: `bundle ${row.bundle}` }) : null, row.description ? el("div", { class: "dim", text: row.description }) : null),
      el("td", {},
        row.url ? el("a", { href: row.url, target: "_blank", rel: "noopener noreferrer", class: "mono", text: row.repo ?? row.url }) : el("span", { class: "dim", text: "-" }),
        row.branch ? el("div", { class: "dim mono", text: row.branch }) : null),
      el("td", {},
        row.team || !row.subscription ? el("span", { class: "mono", text: row.team || "-" }) : teamHint(row.subscription),
        row.team_members?.length ? el("div", { class: "dim proj-note", text: row.team_members.join(", ") }) : null),
      el("td", {}, (row.tags ?? []).map((t) => chip(t))),
      el("td", { class: "mono" }, (row.teams ?? []).join(", ") || "-"),
      el("td", { class: "mono" }, (row.owners ?? []).join(", ") || "-"),
      el("td", {}, String(row.pipelines?.pipelines?.length ?? 0)),
      el("td", { class: "wrap" }, status(row)),
      el("td", {}, el("button", { type: "button", class: "btn", text: "Open", title: "Show only this project's bundle on the other views", onclick: () => options.choose(row.id) })))))));
}

/** The Projects view: every followed project, filtered, and the home's own problems. */
export function projectsView(rows: ProjectRow[], problems: string[], options: Options): HTMLElement[] {
  const shown = rows.filter(matches);
  const intro = [
    el("h1", { text: "Projects" }),
    el("p", { class: "sub" },
      `${rows.length} repositor${rows.length === 1 ? "y" : "ies"} this home follows. Add or change them in `,
      el("code", { text: "projects/" }), " (YAML or Python); problems in those files show here."),
  ];
  const listed = problems.length
    ? el("div", { class: "panel proj-problems" }, el("h3", { text: `${problems.length} problem${problems.length === 1 ? "" : "s"} in this home` }),
      el("ul", { class: "problems" }, problems.map((p) => el("li", { class: "mono wrap", text: p }))))
    : null;
  if (!rows.length) return [...intro, listed, el("div", { class: "notice", text: "No projects yet. Add a file to projects/ in the home repository." })].filter((n) => n !== null);
  return [
    ...intro,
    listed,
    el("div", { class: "panel" },
      filterBar(rows, options.rerender),
      shown.length ? table(shown, options) : el("div", { class: "empty", text: "No project matches these filters." }),
      shown.length !== rows.length ? el("p", { class: "sub", text: `${shown.length} of ${rows.length} shown.` }) : null),
  ].filter((n) => n !== null);
}

/** A banner for the home's own problems (a broken subscription file, no GitHub token), on every other view. */
export function homeBanner(problems: string[], view: string): HTMLElement | null {
  if (!problems.length || view === "projects") return null;
  return el("div", { class: "banner bad", "aria-label": "Home problems" },
    el("div", {}, el("strong", { text: `${problems.length} problem${problems.length === 1 ? "" : "s"} in the home repository` }),
      el("span", { text: ". " }), el("a", { href: "#/projects", text: "See them in Projects" }), el("span", { text: "." })),
    el("div", { class: "mono wrap dim", text: problems[0] }));
}
