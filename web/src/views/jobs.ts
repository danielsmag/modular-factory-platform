// Jobs: a table of every job, a form to make one, and a page per job (job-page.ts).
//
// A job is one run of a pipe. A worker moves it through the steps that have a deployed agent; a person answers
// the human steps; a coding tool can report the rest (see the MCP tools). The page shows all of them alike.
//
// Routes: #/jobs, #/jobs/<id>, and a step's or the job's panel on it (see job-route.ts).
import { bindEdgeGrip, makeGrip, storedWidths, storeWidths } from "../lib/col-resize";
import { el } from "../lib/dom";
import { ago, inTimeRange, plural, stamp, TIME_RANGES } from "../lib/format";
import { noPanel } from "../lib/side-panel";
import { tableBox } from "../lib/table-box";
import type { Choice } from "../lib/table-box";
import { keepTraces } from "../lib/trace-view";
import { BLOCKED, EFFORT_HELP, STATUS, decisionLine, deciderName, displayStatus, effortOptions, failure, field, issueLink, issueText, jobLabel, look, notice, priorityChip, priorityOptions, prLink, statusPill, stopped } from "./job-common";
import type { Shown } from "./job-common";
import * as data from "./job-data";
import type { Effort, Job, Listing, Priority, ProjectChoice, Slot, Status } from "./job-data";
import { jobPage } from "./job-page";
import { jobHref, jobsRoute } from "./job-route";
import type { JobsRoute } from "./job-route";

export { displayStatus, jobsRoute };
export type { JobsRoute, Shown };
export { jobFilesSidebar } from "./job-files";

type Options = {
  query: string;
  filter: string;
  setFilter: (filter: string) => void;
  rerender: () => void;
};

const ORDER: Shown[] = ["running", "blocked", "waiting", "done", "failed", "rejected"];

const COLS = [
  { id: "job", label: "Job", min: 160 },
  { id: "project", label: "Project", min: 80 },
  { id: "team", label: "Team", min: 72 },
  { id: "pipe", label: "Pipe", min: 72 },
  { id: "step", label: "Step", min: 72 },
  { id: "status", label: "Status", min: 96 },
  { id: "decided", label: "Decided", min: 96 },
  { id: "made", label: "Made", min: 132 },
] as const;
type ColId = (typeof COLS)[number]["id"];
const COL_WIDTHS = "mfactory.jobs.cols";
const SORT_KEY = "mfactory.jobs.sort";
const TIME_KEY = "mfactory.jobs.time";
const DEFAULT_WIDTHS: Record<ColId, number> = {
  job: 280, project: 160, team: 100, pipe: 100, step: 100, status: 130, decided: 140, made: 180,
};

type Sort = { key: ColId; dir: 1 | -1 };

function readSort(): Sort {
  try {
    const raw = JSON.parse(localStorage.getItem(SORT_KEY) || "null") as Sort | null;
    if (raw && COLS.some((c) => c.id === raw.key) && (raw.dir === 1 || raw.dir === -1)) return raw;
  } catch {
    // the default below
  }
  return { key: "made", dir: -1 };
}

function readTime(): string {
  try {
    const raw = localStorage.getItem(TIME_KEY) ?? "";
    return TIME_RANGES.some((r) => r.value === raw) ? raw : "";
  } catch {
    return "";
  }
}

let sort: Sort = readSort();
let timeRange = readTime();

function sortValue(job: Job, key: ColId): string | number {
  switch (key) {
    case "job": return job.key.toLowerCase();
    case "project": return job.project.toLowerCase();
    case "team": return (job.team || "").toLowerCase();
    case "pipe": return job.pipe.toLowerCase();
    case "step": return job.step.toLowerCase();
    case "status": return ORDER.indexOf(displayStatus(job));
    case "decided": return (job.decided ? deciderName(job.decided.by, job.decided.by_name) : "").toLowerCase();
    case "made": return Date.parse(job.created_at) || 0;
  }
}

function sortJobs(list: Job[]): Job[] {
  return list.slice().sort((a, b) => {
    const x = sortValue(a, sort.key);
    const y = sortValue(b, sort.key);
    if (x < y) return -sort.dir;
    if (x > y) return sort.dir;
    return b.id - a.id;
  });
}

function applyColWidths(table: HTMLTableElement): void {
  const widths = storedWidths(COL_WIDTHS);
  const cols = [...table.querySelectorAll("col")];
  table.style.tableLayout = "fixed";
  COLS.forEach((col, i) => {
    const w = widths[col.id] ?? DEFAULT_WIDTHS[col.id];
    if (cols[i]) cols[i].style.width = `${Math.max(col.min, w)}px`;
  });
}

function bindJobsTable(table: HTMLTableElement, rerender: () => void): void {
  applyColWidths(table);
  const heads = [...table.querySelectorAll("thead th")];
  COLS.forEach((col, i) => {
    const th = heads[i];
    if (!(th instanceof HTMLElement) || th.querySelector(".col-grip")) return;
    th.style.position = "relative";
    const grip = makeGrip("col-grip", `Resize ${col.label}`);
    th.append(grip);
    bindEdgeGrip(grip, th, {
      min: col.min,
      max: 640,
      onWidth: (width) => {
        const widths = storedWidths(COL_WIDTHS);
        widths[col.id] = Math.max(col.min, width);
        storeWidths(COL_WIDTHS, widths);
        applyColWidths(table);
      },
      onReset: () => {
        const widths = storedWidths(COL_WIDTHS);
        delete widths[col.id];
        storeWidths(COL_WIDTHS, widths);
        rerender();
      },
    });
  });
}

/** Whether a job has an open pull request: one the build opened that the job has not finished with. */
function openPr(job: Job): boolean {
  return job.pr !== null && !["done", "rejected", "failed"].includes(job.status);
}

// ---- the table of jobs ----
function rowMatches(job: Job, query: string): boolean {
  const q = query.trim().toLowerCase();
  if (!q) return true;
  return [jobLabel(job), issueText(job.issue), job.title, job.project, job.pipe, job.step, stopped(job), look(job).text].some((t) => t.toLowerCase().includes(q));
}

function newJobForm(choices: ProjectChoice[], options: Options): HTMLElement {
  const form = data.drafts.job;
  if (!choices.some((c) => c.name === form.project)) form.project = choices[0]?.name ?? "";
  const chosen = choices.find((c) => c.name === form.project);
  if (form.pipe && !chosen?.pipes.includes(form.pipe)) form.pipe = "";
  const sending = data.pendingOf("new")?.state === "sending";
  const canMake = (): boolean => !sending && form.project !== "" && form.title.trim() !== "" && !chosen?.problem;
  const create = async (): Promise<void> => {
    const id = await data.createJob(form.project, form.pipe, form.title.trim(), form.text, form.priority, form.effort);
    if (id === null) return;
    Object.assign(form, { open: false, pipe: "", title: "", text: "", priority: "normal", effort: "default" });
    location.hash = jobHref(id);
  };
  // The button follows the title as it is typed: nothing redraws the page under the cursor.
  const make = el("button", { type: "button", class: "btn primary", disabled: !canMake(), "data-focus": "job-create", onclick: () => void create(), text: sending ? "Making…" : "Make job" });
  return el("div", { class: "panel conn-form job-form" },
    el("h3", { text: "New job" }),
    el("div", { class: "conn-grid" },
      field("Project", el("select", {
        "data-focus": "job-project",
        onchange: (ev: Event) => {
          form.project = (ev.target as HTMLSelectElement).value;
          form.pipe = "";
          options.rerender();
        },
      }, choices.map((c) => el("option", { value: c.name, selected: c.name === form.project, text: c.name })))),
      field("Pipe", el("select", {
        "data-focus": "job-pipe",
        onchange: (ev: Event) => {
          form.pipe = (ev.target as HTMLSelectElement).value;
        },
      }, el("option", { value: "", selected: form.pipe === "", text: chosen?.default ? `${chosen.default} (the project's default)` : "The project's default" }),
      (chosen?.pipes ?? []).filter((p) => p !== chosen?.default).map((p) => el("option", { value: p, selected: p === form.pipe, text: p }))),
      "The pipe is read now, and the job keeps it."),
      field("Priority", el("select", {
        "data-focus": "job-priority",
        onchange: (ev: Event) => {
          form.priority = (ev.target as HTMLSelectElement).value as Priority;
        },
      }, priorityOptions(form.priority)), "Agents take the most urgent job first."),
      field("Effort", el("select", {
        "data-focus": "job-effort",
        onchange: (ev: Event) => {
          form.effort = (ev.target as HTMLSelectElement).value as Effort;
        },
      }, effortOptions(form.effort)), EFFORT_HELP),
      field("Title", el("input", {
        type: "text", value: form.title, maxlength: 200, "data-focus": "job-title", placeholder: "Printing fails on page 2",
        oninput: (ev: Event) => {
          form.title = (ev.target as HTMLInputElement).value;
          make.disabled = !canMake();
        },
      }))),
    field("Request", el("textarea", {
      rows: 5, "data-focus": "job-text", placeholder: "What the first step reads: the problem, where it happens, what was expected.",
      oninput: (ev: Event) => {
        form.text = (ev.target as HTMLTextAreaElement).value;
      },
    }, form.text)),
    chosen?.problem ? el("p", { class: "bad-text", text: `${chosen.name}: ${chosen.problem}` }) : null,
    failure("new", "The job was not made"),
    el("div", { class: "conn-actions" },
      make,
      el("button", { type: "button", class: "btn", onclick: () => {
        form.open = false;
        options.rerender();
      }, text: "Cancel" })));
}

function listView(slot: Slot<Listing>, options: Options): HTMLElement[] {
  const form = data.drafts.job;
  const head = (count: string): HTMLElement => el("div", { class: "head" },
    el("div", {}, el("h1", { text: "Jobs" }),
      el("p", { class: "sub", text: count || "Runs of a pipe. A worker moves them through the steps that have a deployed agent; a person answers the rest." })),
    el("button", { type: "button", class: "btn primary", "aria-expanded": String(form.open), "data-focus": "job-new", text: "New job", onclick: () => {
      form.open = !form.open;
      options.rerender();
    } }));
  if (slot.state === "loading") return [head(""), el("p", { class: "dim", text: "Loading…" })];
  if (slot.state === "failed") return [head(""), el("p", { class: "error", text: `Could not load jobs: ${slot.message}` })];
  const { error } = slot.data;
  const jobs = slot.data.jobs;
  const count = (status: Shown): number => jobs.filter((j) => displayStatus(j) === status).length;
  const running = count("running");
  const blocked = count("blocked");
  const waiting = count("waiting");
  const pick = options.filter;
  const open = (id: number): void => {
    location.hash = jobHref(id);
  };
  const rows = (shown: Job[]): HTMLElement[] => shown.map((job) => el("tr", {
    class: "link", tabindex: 0, "data-focus": `jobrow:${job.id}`,
    onclick: (ev: Event) => {
      if (!(ev.target as HTMLElement).closest("a")) open(job.id);
    },
    onkeydown: (ev: KeyboardEvent) => {
      if (ev.key === "Enter") open(job.id);
    },
  },
    el("td", { class: "wrap" },
      el("a", { class: "pname", href: jobHref(job.id) }, el("span", { class: "mono dim", text: `${jobLabel(job)} ` }), job.title),
      " ", priorityChip(job), " ", issueLink(job), " ", prLink(job),
      stopped(job) ? el("div", { class: "dim job-note", text: stopped(job) }) : null),
    el("td", { class: "mono", text: job.project }),
    el("td", { class: "mono", text: job.team || "-" }),
    el("td", { class: "mono", text: job.pipe }),
    el("td", { class: "mono", text: job.step }),
    el("td", {}, statusPill(job)),
    el("td", { class: "nowrap" }, (job.decided && decisionLine(job.decided.outcome, job.decided.by, job.decided.by_name)) ?? "-"),
    el("td", { class: "dim nowrap", title: ago(job.created_at), text: stamp(job.created_at) })));
  const table = tableBox<Job>({
    id: "jobs",
    title: "Jobs",
    items: jobs,
    text: (job) => `${jobLabel(job)} ${job.project} ${issueText(job.issue)} ${job.title} ${stopped(job)} ${job.team} ${job.decided?.by_name ?? ""} ${stamp(job.created_at)}`,
    picks: [
      { key: "team", label: "Team", all: "all teams", values: (job) => (job.team ? [job.team] : []) },
      { key: "project", label: "Project", all: "all projects", values: (job) => [job.project] },
      { key: "pipe", label: "Pipe", all: "all pipes", values: (job) => [job.pipe] },
      { key: "step", label: "Step", all: "all steps", values: (job) => [job.step] },
      { key: "decider", label: "Decided by", all: "anyone", values: (job) => (job.decided ? [deciderName(job.decided.by, job.decided.by_name)] : []) },
    ],
    choices: [timeChoice(options)],
    choice: statusChoice(jobs, options),
    order: sortJobs,
    paged: true,
    keep: (job) => (pick === "all" || (pick === "prs" ? openPr(job) : displayStatus(job) === pick)) && rowMatches(job, options.query) && inTimeRange(job.created_at, timeRange),
    empty: "No jobs yet. Make one with New job.",
    table: (shown) => {
      const node = el("table", { class: "jobs jobs-table" },
        el("colgroup", {}, COLS.map((col) => el("col", { "data-col": col.id }))),
        el("thead", {}, el("tr", {}, COLS.map((col) => sortHeader(col, options.rerender)))),
        el("tbody", {}, rows(shown)));
      bindJobsTable(node, options.rerender);
      return el("div", { class: "scroll" }, node);
    },
    rerender: options.rerender,
  });
  const form_ = form.open ? projectsForm(options) : null;
  return [
    head(`${plural(jobs.length, "job")} · ${running} running${blocked ? ` · ${blocked} blocked` : ""} · ${waiting} waiting for a person`),
    error ? el("div", { class: "banner bad", "aria-label": "Jobs database" },
      el("div", {}, el("strong", { text: "Jobs are not available" }), el("span", { text: ". They are kept in the platform database." })),
      el("div", { class: "mono wrap dim", text: error })) : null,
    form_,
    table,
  ].filter((node) => node !== null);
}

function sortHeader(col: (typeof COLS)[number], rerender: () => void): HTMLElement {
  const on = sort.key === col.id;
  return el("th", { scope: "col", "aria-sort": on ? (sort.dir > 0 ? "ascending" : "descending") : "none" },
    el("button", {
      type: "button", class: `sort${on ? " on" : ""}`, "data-focus": `sort:${col.id}`,
      onclick: () => {
        sort = { key: col.id, dir: on ? (sort.dir === 1 ? -1 : 1) : (col.id === "made" || col.id === "status" ? -1 : 1) };
        try {
          localStorage.setItem(SORT_KEY, JSON.stringify(sort));
        } catch {
          // the choice then lasts only as long as the page
        }
        rerender();
      },
    }, col.label, el("span", { class: "arrow", "aria-hidden": "true", text: on ? (sort.dir > 0 ? "▲" : "▼") : "↕" })));
}

function timeChoice(options: Options): Choice {
  return {
    label: "Time", all: "any time", value: timeRange,
    set: (next) => {
      timeRange = next;
      try {
        localStorage.setItem(TIME_KEY, next);
      } catch {
        // the choice then lasts only as long as the page
      }
      options.rerender();
    },
    options: TIME_RANGES.map((r) => ({ value: r.value, text: r.text })),
  };
}

/** The statuses that have jobs, with their counts, and Open PRs: the filter of the jobs table. */
function statusChoice(jobs: Job[], options: Options): Choice {
  const value = options.filter === "all" ? "" : options.filter;
  const prs = jobs.filter(openPr).length;
  const found = ORDER.map((id) => ({ value: id as string, label: id === "blocked" ? BLOCKED.text : STATUS[id as Status].text, n: jobs.filter((j) => displayStatus(j) === id).length }))
    .concat({ value: "prs", label: "Open PRs", n: prs })
    .filter((c) => c.n || c.value === value);
  return {
    label: "Status", all: "all statuses", value, set: (next) => options.setFilter(next || "all"),
    options: found.map((c) => ({ value: c.value, text: `${c.label} (${c.n})` })),
  };
}

/** The New job form, once the projects it offers have arrived. */
function projectsForm(options: Options): HTMLElement {
  const found = data.projects();
  if (found.state === "loading") return el("p", { class: "dim", text: "Loading projects…" });
  if (found.state === "failed") return el("p", { class: "error", text: `Could not load the projects: ${found.message}` });
  const choices = data.choicesOf(found.data);
  if (!choices.length) {
    return notice("There is no project to run a job on. Follow a repository in ", el("code", { text: "projects/" }), " of the home.");
  }
  return newJobForm(choices, options);
}

// ---- the page ----
let redrawNow: () => void = () => {};
let late = false; // a redraw that waited because a text box had the cursor
let listening = false;

/** True while a text box of the Jobs pages has the cursor: a redraw then would take it away. */
export function isEditingJob(): boolean {
  const at = document.activeElement;
  return (at instanceof HTMLInputElement || at instanceof HTMLTextAreaElement) && (at.getAttribute("data-focus") ?? "").startsWith("job-");
}

export function jobsView(route: JobsRoute, options: Options): HTMLElement[] {
  redrawNow = options.rerender;
  if (!listening) {
    listening = true;
    // The page catches up once the cursor leaves the text box.
    document.addEventListener("focusout", () => setTimeout(() => {
      if (late && !isEditingJob()) {
        late = false;
        redrawNow();
      }
    }));
  }
  data.beginDraw(() => {
    if (isEditingJob()) late = true;
    else options.rerender();
  });
  if (route.kind === "job") return jobPage(data.detail(route.id), route.id, route.panel, options.rerender);
  keepTraces([]); // the list reads no run
  noPanel();
  return listView(data.listing(), options);
}
