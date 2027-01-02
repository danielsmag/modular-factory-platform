// Job desk, the home page: jobs as cards on a board, in a column by their status or by their step.
//
// A desk is some projects a user is on (see desks.ts), and it also shows the jobs other projects gave to its teams, to
// who is in them; the organization's admin also has "All jobs", and everyone
// signed in has "Assigned to me", which is their jobs from every desk. The address says which is open
// (#/overview/<id>, /all or /mine), and the browser remembers the last one. Who manages a desk adds and removes its
// users here.
//
// By step, the columns are the steps of the pipes in view, merged by name, then Done and Stopped. Any column can be
// reduced to a strip and expanded again; until the reader chooses, only a step with no jobs is a strip.
//
// In a column of open jobs the most urgent are on top, and of those the newest.
//
// Nothing is dragged: a worker or a person's answer moves a job, and the card moves at the next refresh. A dot says
// what a job is doing, and only the dot of a job a worker holds right now blinks.
//
// What the reader chose (search, filters, the open menu) is kept here, so a redraw keeps it. The view and the sizes of
// the columns are kept in the browser too.
import { bindEdgeGrip, makeGrip, storedWidths, storeWidths } from "../lib/col-resize";
import { el, svg } from "../lib/dom";
import { ago, inTimeRange, plural, stamp, TIME_RANGES, when } from "../lib/format";
import type { User } from "../lib/session";
import { searchIcon } from "../lib/table-box";
import { alertLines } from "./alerts";
import { decisionLine, displayStatus, failure, issueLink, issueText, jobLabel, movesItself, PRIORITY_NAME, priorityChip, prLink, stopped, urgency } from "./job-common";
import * as data from "./job-data";
import type { Job } from "./job-data";
import type { Desk, DeskListing } from "./desks";
import { jobHref } from "./job-route";

type Options = {
  rerender: () => void;
  /** What is wrong with the projects in view, shown with the alerts on top. */
  problems: HTMLElement[];
  /** Null where there is no sign-in: there are no desks then, and the board holds every job. */
  user: User | null;
};

/** A desk to choose: its id as the address writes it. */
type Choice = { key: string; name: string; desk: Desk | null };

const ALL: Choice = { key: "all", name: "All jobs", desk: null };
const MINE: Choice = { key: "mine", name: "Assigned to me", desk: null };
/** The assignee filter's value for a job nobody has. No username starts with a dash. */
const NOBODY = "-";
/** The assignee filter's value for the reader's jobs, theirs or a team's of theirs. */
const ME = "+";
const DESK_KEY = "mfactory.desk";
const VIEW_KEY = "mfactory.desk.view";
const SIZES_KEY = "mfactory.desk.sizes";
const WIDTHS_KEY = "mfactory.desk.widths";
const TIME_KEY = "mfactory.desk.time";
const COL_MIN = 208;
const COL_MAX = 560;

/** One way a column's cards differ, offered in its filter menu. */
type Group = { label: string; of: (job: Job) => string };
type Column = {
  id: string;
  title: string;
  holds: (job: Job) => boolean;
  groups: Group[];
  /** A column of finished jobs: the latest to finish first, and only some of them until asked. */
  finished?: boolean;
  /** A column of one step of the pipes, which its cards then need not name. */
  step?: boolean;
};

const PAGE = 10;

/** What a job is doing, in the word beside its dot. */
function state(job: Job): string {
  const shown = displayStatus(job);
  if (job.waiting_for) return "Blocked"; // even while an agent ends the step it was at
  if (shown === "blocked") return job.working ? "Retrying" : "Blocked";
  if (shown === "running") return job.working || movesItself(job) ? "Working" : "Queued";
  return { waiting: "Waiting", done: "Done", failed: "Failed", rejected: "Rejected" }[shown];
}

/** The dot of each state; the two a worker holds are the ones that blink. */
const DOT: Record<string, string> = {
  Working: "busy", Retrying: "busy", Queued: "queued", Blocked: "blocked", Waiting: "waiting",
  Done: "done", Failed: "stopped", Rejected: "stopped",
};

function finishedAge(job: Job): string {
  const at = new Date(job.finished_at ?? job.created_at).getTime();
  const midnight = new Date().setHours(0, 0, 0, 0);
  if (at >= midnight) return "Today";
  return at >= midnight - 7 * 86400000 ? "Last 7 days" : "Older";
}

const byState: Group = { label: "State", of: state };
const byStep: Group = { label: "Step", of: (job) => job.step };
const byFinished: Group = { label: "Finished", of: finishedAge };

const COLUMNS: Column[] = [
  { id: "running", title: "Running", holds: (job) => displayStatus(job) === "running", groups: [byState, byStep] },
  { id: "blocked", title: "Blocked", holds: (job) => displayStatus(job) === "blocked", groups: [byState, byStep] },
  { id: "waiting", title: "Waiting", holds: (job) => displayStatus(job) === "waiting", groups: [byStep] },
  { id: "done", title: "Done", holds: (job) => job.status === "done", groups: [byFinished], finished: true },
  {
    id: "stopped", title: "Stopped", holds: (job) => job.status === "failed" || job.status === "rejected",
    groups: [{ label: "Result", of: state }, byFinished], finished: true,
  },
];

// ---- the columns of the steps ----
const isOpen = (job: Job): boolean => job.status === "running" || job.status === "waiting";

/**
 * The steps of the pipes of the open jobs, in one order; with none open, those of the newest job's pipe. The pipe with
 * the most open jobs sets the order, and a step only another has goes right after the step before it there.
 */
function stepOrder(jobs: Job[], pipes: Record<string, string[]>): string[] {
  const open = jobs.filter(isOpen);
  const counts = new Map<string, number>();
  for (const job of open.length ? open : jobs.slice(0, 1)) counts.set(job.pipe_digest, (counts.get(job.pipe_digest) ?? 0) + 1);
  const order: string[] = [];
  for (const [digest] of [...counts].sort((a, b) => b[1] - a[1])) {
    let at = 0;
    for (const step of pipes[digest] ?? []) {
      const have = order.indexOf(step);
      if (have >= 0) at = have + 1;
      else order.splice(at++, 0, step);
    }
  }
  // No open job is ever left without a column.
  for (const job of open) if (!order.includes(job.step)) order.push(job.step);
  return order;
}

function columnsFor(view: View, jobs: Job[], pipes: Record<string, string[]>): Column[] {
  if (view === "status") return COLUMNS;
  const steps: Column[] = stepOrder(jobs, pipes).map((name) => ({
    id: `step:${name}`, title: name, holds: (job) => isOpen(job) && job.step === name, groups: [byState], step: true,
  }));
  return [...steps, ...COLUMNS.filter((column) => column.finished)];
}

// ---- what the reader chose ----
const top = { query: "", team: "", priority: "", project: "", pipe: "", tracker: "", assignee: "", time: TIME_RANGES.some((r) => r.value === stored(TIME_KEY)) ? stored(TIME_KEY) : "" };
/** The desk whose users are shown, by its key. */
let peopleOf = "";
/** Per column, what is ticked in each group of its menu. */
const ticked = new Map<string, Map<string, Set<string>>>();
const more = new Set<string>();
let openMenu = "";
let listening = false;

function stored(key: string): string {
  try {
    return localStorage.getItem(key) ?? "";
  } catch {
    return "";
  }
}

function store(key: string, value: string): void {
  try {
    localStorage.setItem(key, value);
  } catch {
    // the choice then lasts only as long as the page
  }
}

type View = "status" | "steps";
let view: View = stored(VIEW_KEY) === "steps" ? "steps" : "status";

/** A column drawn as a strip, or in full. Only what the reader chose against what it would be by itself is kept. */
type Size = "narrow" | "wide";

function storedSizes(): Map<string, Size> {
  try {
    return new Map(Object.entries(JSON.parse(stored(SIZES_KEY) || "{}") as Record<string, Size>));
  } catch {
    return new Map();
  }
}

const sizes = storedSizes();

function resize(column: string, to: Size, itself: Size): void {
  if (to === itself) sizes.delete(column);
  else sizes.set(column, to);
  store(SIZES_KEY, JSON.stringify(Object.fromEntries(sizes)));
  openMenu = "";
}

const chosen = (column: string, group: string): Set<string> => ticked.get(column)?.get(group) ?? new Set();

function toggle(column: string, group: string, value: string): void {
  const groups = ticked.get(column) ?? new Map<string, Set<string>>();
  const values = groups.get(group) ?? new Set<string>();
  if (!values.delete(value)) values.add(value);
  ticked.set(column, groups.set(group, values));
}

const ticks = (column: string): { group: string; value: string }[] =>
  [...(ticked.get(column) ?? [])].flatMap(([group, values]) => [...values].map((value) => ({ group, value })));

/** Closes the menu where it is, with no redraw: a redraw would take away whatever was clicked. */
function closeMenu(): void {
  openMenu = "";
  document.querySelector(".desk-menu")?.remove();
  document.querySelector(".desk-filter[aria-expanded='true']")?.setAttribute("aria-expanded", "false");
}

function listen(): void {
  if (listening) return;
  listening = true;
  document.addEventListener("click", (ev) => {
    if (openMenu && !(ev.target as Element).closest(".desk-menu, .desk-filter")) closeMenu();
  });
  document.addEventListener("keydown", (ev) => {
    if (ev.key !== "Escape" || !openMenu) return;
    const button = document.querySelector<HTMLElement>(".desk-filter[aria-expanded='true']");
    closeMenu();
    button?.focus();
  });
  window.addEventListener("hashchange", () => {
    openMenu = "";
  });
}

/** A button the mouse never focuses, so a click leaves no focus ring. The keyboard reaches it as any other. */
function quietButton(attributes: Record<string, unknown>, ...kids: (Node | string)[]): HTMLElement {
  return el("button", { type: "button", onmousedown: (ev: Event) => ev.preventDefault(), ...attributes }, ...kids);
}

function lineIcon(path: string, cls: string): SVGElement {
  return svg("svg", { class: cls, viewBox: "0 0 16 16", fill: "none", stroke: "currentColor", "stroke-width": "1.5", "stroke-linecap": "round", "stroke-linejoin": "round", "aria-hidden": "true" },
    svg("path", { d: path }));
}

const dot = (kind: string): HTMLElement => el("i", { class: `desk-dot ${kind}`, "aria-hidden": "true" });

// ---- a card ----
function card(job: Job, inStep: boolean): HTMLElement {
  const now = state(job);
  // A finished job's step only repeats its status, and a column of a step already says which.
  const step = inStep || job.step === job.status ? "" : ` · ${job.step}`;
  const href = jobHref(job.id);
  return el("article", {
    class: "desk-card",
    onclick: (ev: Event) => {
      if (!(ev.target as Element).closest("a")) location.hash = href;
    },
  },
    el("div", { class: "desk-card-top" },
      el("span", { text: `${jobLabel(job)} · ${job.project}` }),
      priorityChip(job),
      el("span", { class: "desk-when", title: `${when(job.created_at)} · ${ago(job.created_at)}`, text: stamp(job.created_at) })),
    el("a", { class: "desk-card-title", href, "data-focus": `desk:job:${job.id}`, text: job.title }),
    el("div", { class: "desk-state" }, dot(DOT[now]), `${now}${step}`),
    stopped(job) ? el("p", { class: "desk-note", text: stopped(job) }) : null,
    job.assignee || job.team || job.decided ? el("div", { class: "desk-people" },
      job.assignee ? el("span", { class: "chip assignee", title: "Assignee", text: job.assignee_name }) : null,
      job.team ? el("span", { class: "chip", title: "Team", text: job.team }) : null,
      job.decided ? decisionLine(job.decided.outcome, job.decided.by, job.decided.by_name) : null) : null,
    el("div", { class: "desk-links" },
      issueLink(job), prLink(job),
      displayStatus(job) === "waiting" ? el("span", { class: "desk-answer", text: "Answer →" }) : null));
}

// ---- a column ----
function menu(column: Column, jobs: Job[], rerender: () => void): HTMLElement | null {
  const groups = column.groups.map((group) => {
    const picked = chosen(column.id, group.label);
    const values = [...new Set([...jobs.map(group.of), ...picked])].sort();
    return { group, picked, values };
  }).filter((g) => g.values.length > 1 || g.picked.size);
  if (!groups.length) return null;
  return el("div", { class: "desk-menu", role: "menu", "aria-label": `Filter ${column.title}` },
    groups.map(({ group, picked, values }) => el("div", { role: "group", "aria-label": group.label },
      el("div", { class: "desk-menu-label", text: group.label }),
      values.map((value) => quietButton({
        class: "desk-option", role: "menuitemcheckbox", "aria-checked": String(picked.has(value)),
        "data-focus": `desk:${column.id}:${group.label}:${value}`,
        onclick: () => {
          toggle(column.id, group.label, value);
          rerender();
        },
      },
        lineIcon("M3 8.5l3.5 3.5L13 4.5", "desk-check"),
        el("span", { text: value }),
        el("span", { class: "desk-n", text: String(jobs.filter((job) => group.of(job) === value).length) }))))));
}

const columnDot = (column: Column): HTMLElement | null => (column.step ? null : dot(column.id));

/** A reduced column: all of it is one button, which says what it holds. */
function strip(column: Column, count: string, expand: () => void): HTMLElement {
  const mark = columnDot(column);
  return el("section", { class: "desk-col narrow", "aria-label": column.title },
    quietButton({
      class: "desk-strip", title: `Expand ${column.title}`, "aria-expanded": "false",
      "aria-label": `Expand ${column.title}, ${count} ${count === "1" ? "job" : "jobs"}`,
      "data-focus": `desk:size:${column.id}`, onclick: expand,
    },
      lineIcon("M6 4l4 4-4 4", "desk-size-ico"),
      ...(mark ? [mark] : []),
      el("span", { class: "desk-n", text: count }),
      el("span", { class: "desk-strip-name", text: column.title })));
}

/** `itself` is the size the column would have had the reader not chosen one. */
function columnNode(column: Column, jobs: Job[], size: Size, itself: Size, rerender: () => void): HTMLElement {
  const mine = jobs.filter(column.holds);
  const at = (job: Job): number => new Date((column.finished && job.finished_at) || job.created_at).getTime();
  const shown = mine
    .filter((job) => column.groups.every((group) => {
      const picked = chosen(column.id, group.label);
      return !picked.size || picked.has(group.of(job));
    }))
    // What is finished has nothing left to hurry.
    .sort((a, b) => (column.finished ? 0 : urgency(a) - urgency(b)) || at(b) - at(a));
  const rows = column.finished && !more.has(column.id) ? shown.slice(0, PAGE) : shown;
  const picked = ticks(column.id);
  const count = picked.length ? `${shown.length} of ${mine.length}` : String(mine.length);
  const turn = (to: Size) => (): void => {
    resize(column.id, to, itself);
    rerender();
  };
  if (size === "narrow") return strip(column, count, turn("wide"));
  const list = menu(column, mine, rerender);
  const open = list !== null && openMenu === column.id;
  return el("section", { class: "desk-col", "aria-label": column.title },
    el("div", { class: "desk-col-head" },
      columnDot(column),
      el("h2", { text: column.title }),
      el("span", { class: "desk-n", text: count }),
      list ? quietButton({
        class: `desk-filter${picked.length ? " on" : ""}`, title: "Filter",
        "aria-label": `Filter ${column.title}${picked.length ? ", active" : ""}`,
        "aria-haspopup": "menu", "aria-expanded": String(open), "data-focus": `desk:filter:${column.id}`,
        onclick: () => {
          openMenu = open ? "" : column.id;
          rerender();
        },
      }, lineIcon("M2 4.5h12M4.5 8h7M7 11.5h2", "desk-filter-ico")) : null,
      quietButton({
        class: "desk-size", title: `Reduce ${column.title}`, "aria-label": `Reduce ${column.title}`, "aria-expanded": "true",
        "data-focus": `desk:size:${column.id}`, onclick: turn("narrow"),
      }, lineIcon("M10 4L6 8l4 4", "desk-size-ico"))),
    picked.length ? el("div", { class: "desk-picked" }, picked.map(({ group, value }) => quietButton({
      "aria-label": `Remove the filter ${value}`, "data-focus": `desk:picked:${column.id}:${value}`,
      onclick: () => {
        toggle(column.id, group, value);
        rerender();
      },
    }, `${value} ×`))) : null,
    open ? list : null,
    rows.map((job) => card(job, !!column.step)),
    rows.length ? null : el("p", { class: "desk-empty", text: mine.length ? "Nothing matches." : "No jobs" }),
    rows.length < shown.length ? quietButton({
      class: "desk-more", "data-focus": `desk:more:${column.id}`,
      onclick: () => {
        more.add(column.id);
        rerender();
      },
    }, `Show ${shown.length - rows.length} more`) : null);
}

// ---- the desk ----
let shownDesk = "";

/** The desk the address names, else the last one opened, else the first. */
function chooseDesk(choices: Choice[]): Choice | null {
  const asked = location.hash.replace(/^#\/?/, "").split("/")[1] ?? "";
  const found = [asked, stored(DESK_KEY)].map((key) => choices.find((c) => c.key === key)).find(Boolean) ?? choices[0] ?? null;
  if (!found) return null;
  if (found.key !== shownDesk) {
    // What narrowed one desk's board means nothing on another.
    if (shownDesk) clearFilters();
    shownDesk = found.key;
    more.clear();
    openMenu = "";
    store(DESK_KEY, found.key);
  }
  return found;
}

function deskPicker(choices: Choice[], chosen: Choice | null): HTMLElement | null {
  if (!chosen || (chosen === ALL && choices.length === 1)) return null;
  if (choices.length === 1) return el("span", { class: "desk-one", text: chosen.name });
  return el("select", {
    class: "tbox-select", "aria-label": "Desk", title: "Desk", "data-focus": "desk-pick",
    onchange: (ev: Event) => {
      location.hash = `#/overview/${(ev.target as HTMLSelectElement).value}`;
    },
  }, choices.map((c) => el("option", { value: c.key, text: c.name, selected: c.key === chosen.key })));
}

// ---- the toolbar ----
function viewSwitch(rerender: () => void): HTMLElement {
  const tab = (id: View, text: string): HTMLElement => quietButton({
    "aria-pressed": String(view === id), "data-focus": `desk:view:${id}`, text,
    onclick: () => {
      if (view === id) return;
      view = id;
      store(VIEW_KEY, id);
      // What is ticked in one view's columns means nothing in the other's.
      ticked.clear();
      openMenu = "";
      rerender();
    },
  });
  return el("div", { class: "tabs", role: "group", "aria-label": "Columns by" }, tab("status", "Status"), tab("steps", "Steps"));
}

function clearFilters(): void {
  Object.assign(top, { query: "", team: "", priority: "", project: "", pipe: "", tracker: "", assignee: "", time: "" });
  store(TIME_KEY, "");
  ticked.clear();
}

const trackerOf = (job: Job): string => job.issue?.source ?? "manual";

const LEVELS = Object.values(PRIORITY_NAME);

const PICKS = [
  { key: "team", label: "Team", all: "all teams", of: (job: Job) => job.team },
  { key: "priority", label: "Priority", all: "any priority", of: (job: Job) => PRIORITY_NAME[job.priority] },
  { key: "project", label: "Project", all: "all projects", of: (job: Job) => job.project },
  { key: "pipe", label: "Pipe", all: "all pipes", of: (job: Job) => job.pipe },
  { key: "tracker", label: "Tracker", all: "all trackers", of: trackerOf },
] as const;

function matches(job: Job): boolean {
  const q = top.query.trim().toLowerCase();
  if (!PICKS.every((pick) => !top[pick.key] || pick.of(job) === top[pick.key])) return false;
  if (top.assignee && !(top.assignee === ME ? job.mine : (job.assignee || NOBODY) === top.assignee)) return false;
  if (!inTimeRange(job.created_at, top.time)) return false;
  return !q || [jobLabel(job), job.project, issueText(job.issue), job.title, job.step, stopped(job), job.team, job.assignee_name, job.decided?.by_name ?? "", stamp(job.created_at)].some((t) => t.toLowerCase().includes(q));
}

function assigneePick(jobs: Job[], me: string, rerender: () => void): HTMLElement {
  const others = new Map(jobs.filter((j) => j.assignee && j.assignee !== me).map((j) => [j.assignee, j.assignee_name]));
  if (top.assignee && ![ME, NOBODY].includes(top.assignee) && !others.has(top.assignee)) others.set(top.assignee, top.assignee);
  const options = [["", "anyone"], [ME, "assigned to me"], [NOBODY, "unassigned"], ...[...others].sort((a, b) => a[1].localeCompare(b[1]))];
  return el("select", {
    class: "tbox-select", "aria-label": "Assignee", title: "Assignee", "data-focus": "desk-assignee",
    onchange: (ev: Event) => {
      top.assignee = (ev.target as HTMLSelectElement).value;
      rerender();
    },
  }, options.map(([value, text]) => el("option", { value, text, selected: top.assignee === value })));
}

/** `me` is null where the assignee is no choice: without sign-in, and on "Assigned to me". */
function toolbar(jobs: Job[], columns: Column[], me: string | null, rerender: () => void): HTMLElement {
  const active = top.query !== "" || top.assignee !== "" || top.time !== "" || PICKS.some((pick) => top[pick.key]) || columns.some((c) => ticks(c.id).length);
  return el("div", { class: "desk-tools" },
    viewSwitch(rerender),
    el("label", { class: "tbox-search" }, searchIcon(),
      el("input", {
        type: "search", class: "tbox-input", placeholder: "Search jobs", value: top.query, "aria-label": "Search jobs",
        "data-focus": "desk-search",
        oninput: (ev: Event) => {
          top.query = (ev.target as HTMLInputElement).value;
          rerender();
        },
      })),
    el("select", {
      class: "tbox-select", "aria-label": "Time", title: "Time", "data-focus": "desk-time",
      onchange: (ev: Event) => {
        top.time = (ev.target as HTMLSelectElement).value;
        store(TIME_KEY, top.time);
        rerender();
      },
    }, el("option", { value: "", text: "any time", selected: !top.time }),
    TIME_RANGES.map((r) => el("option", { value: r.value, text: r.text, selected: top.time === r.value }))),
    me === null ? null : assigneePick(jobs, me, rerender),
    PICKS.map((pick) => {
      const values = [...new Set([...jobs.map(pick.of), ...(top[pick.key] ? [top[pick.key]] : [])])].filter(Boolean).sort();
      if (pick.key === "priority") values.sort((a, b) => LEVELS.indexOf(a) - LEVELS.indexOf(b));
      // A team is worth picking when it sets some jobs apart, even with one team: the others have none.
      const apart = values.length > 1 || (pick.key === "team" && values.length === 1 && jobs.some((job) => !job.team));
      if (!apart && !top[pick.key]) return null;
      return el("select", {
        class: "tbox-select", "aria-label": pick.label, title: pick.label, "data-focus": `desk-${pick.key}`,
        onchange: (ev: Event) => {
          top[pick.key] = (ev.target as HTMLSelectElement).value;
          rerender();
        },
      }, el("option", { value: "", text: pick.all, selected: !top[pick.key] }),
      values.map((value) => el("option", { value, text: value, selected: top[pick.key] === value })));
    }),
    active ? el("button", {
      type: "button", class: "btn tbox-clear", text: "Clear",
      onclick: () => {
        clearFilters();
        rerender();
      },
    }) : null);
}

/** The counts under the title, each with the dot it stands for. */
function summary(jobs: Job[]): HTMLElement {
  const count = (test: (job: Job) => boolean): number => jobs.filter(test).length;
  const parts = [
    { kind: "busy", n: count((job) => job.working), text: "working now" },
    { kind: "blocked", n: count((job) => displayStatus(job) === "blocked"), text: "blocked" },
    { kind: "waiting", n: count((job) => displayStatus(job) === "waiting"), text: "waiting for a person" },
  ];
  return el("div", { class: "desk-summary" },
    el("span", { text: plural(jobs.length, "job") }),
    parts.filter((p) => p.n).map((p) => el("span", {}, dot(p.kind), `${p.n} ${p.text}`)));
}

// ---- who is on the desk ----
function peoplePanel(desk: Desk, choices: DeskListing["choices"]): HTMLElement {
  const sending = data.pendingOf(`desk:${desk.id}`)?.state === "sending";
  const names = new Map(choices.people.map((p) => [p.username, p.name]));
  const left = choices.people.filter((p) => !desk.users.includes(p.username));
  const chip = (username: string): HTMLElement => {
    const name = names.get(username) ?? username;
    return desk.manage
      ? el("button", {
        type: "button", class: "chip", disabled: sending, "aria-label": `Remove ${name}`, text: `${name} ×`,
        onclick: () => void data.setDeskUsers(desk, desk.users.filter((u) => u !== username)),
      })
      : el("span", { class: "chip", text: name });
  };
  return el("section", { class: "panel desk-members", "aria-label": "People on the desk" },
    el("div", { class: "desk-chips" }, desk.users.length ? desk.users.map(chip) : el("span", { class: "dim", text: "No users by name." })),
    desk.teams.length ? el("div", { class: "dim", text: `Also the members of: ${desk.teams.join(", ")}` }) : null,
    desk.manage ? el("select", {
      class: "tbox-select", "aria-label": "Add a user", "data-focus": "desk-add-user", disabled: sending || !left.length,
      onchange: (ev: Event) => void data.setDeskUsers(desk, [...desk.users, (ev.target as HTMLSelectElement).value]),
    }, el("option", { value: "", text: "Add a user", disabled: true, selected: true }),
    left.map((p) => el("option", { value: p.username, text: `${p.name} (${p.username})` }))) : null);
}

// ---- the page ----
export function jobDesk(options: Options): HTMLElement[] {
  listen();
  data.beginDraw(options.rerender);
  const signedIn = options.user !== null;
  const listed = signedIn ? data.desks() : null;
  const own: Choice[] = listed?.state === "ready" ? listed.data.desks.map((desk) => ({ key: String(desk.id), name: desk.name, desk })) : [];
  const first = !signedIn || options.user?.org_admin ? [ALL, ...own] : own;
  const choices = signedIn ? [...first, MINE] : first;
  const chosen = listed?.state === "loading" ? null : chooseDesk(choices);
  const slot = chosen ? data.listing(chosen === MINE ? "mine" : chosen.desk?.id ?? null) : null;
  const jobs = slot?.state === "ready" ? slot.data.jobs : [];
  const head = el("div", { class: "head" },
    el("div", {}, el("div", { class: "desk-title" }, el("h1", { text: "Job desk" }), deskPicker(choices, chosen)),
      slot?.state === "ready" ? summary(jobs) : null),
    el("div", { class: "job-actions" },
      chosen?.desk ? el("button", {
        type: "button", class: "btn", "data-focus": "desk-people", "aria-expanded": String(peopleOf === chosen.key), text: "People",
        onclick: () => {
          peopleOf = peopleOf === chosen.key ? "" : chosen.key;
          options.rerender();
        },
      }) : null,
      el("button", { type: "button", class: "btn primary", "data-focus": "desk-new", text: "New job", onclick: () => {
      data.drafts.job.open = true;
      location.hash = "#/jobs";
    } })));
  const desk = chosen?.desk ?? null;
  const people = desk && peopleOf === chosen?.key && listed?.state === "ready"
    ? [failure(`desk:${desk.id}`, "The desk was not changed"), peoplePanel(desk, listed.data.choices)]
    : [];
  const page = (...kids: (HTMLElement | null)[]): HTMLElement[] => [el("div", { class: "desk" }, alertLines(options.problems, options.user?.username ?? "", options.rerender), head, people, kids)];
  const note = (...kids: (Node | string)[]): HTMLElement => el("p", { class: "dim" }, ...kids);
  if (listed?.state === "failed") return page(el("p", { class: "error", text: `Could not load your desks: ${listed.message}` }));
  if (listed?.state === "loading") return page(note("Loading…"));
  if (!chosen || !slot) {
    return page(note("You are on no job desk yet. An admin adds you to one. Everything you may see is on the ",
      el("a", { href: "#/jobs", text: "Jobs page" }), "."));
  }
  if (chosen.desk && !chosen.desk.projects.length && !chosen.desk.teams.length) {
    return page(note("This desk has no projects or teams yet. ", el("a", { href: "#/config/desks", text: "Job desks" }), "."));
  }
  if (slot.state === "loading") return page(note("Loading…"));
  if (slot.state === "failed") return page(el("p", { class: "error", text: `Could not load jobs: ${slot.message}` }));
  const { error } = slot.data;
  const shown = jobs.filter(matches);
  // Project and pipe say whose steps the board is of; the other filters only narrow the cards.
  const scope = jobs.filter((job) => (!top.project || job.project === top.project) && (!top.pipe || job.pipe === top.pipe));
  const columns = columnsFor(jobs.length ? view : "status", scope, slot.data.pipes);
  const board = columns.map((column) => {
    const itself: Size = column.step && !scope.some(column.holds) ? "narrow" : "wide";
    const size = sizes.get(column.id) ?? itself;
    return { column, size, node: columnNode(column, shown, size, itself, options.rerender) };
  });
  const saved = storedWidths(WIDTHS_KEY);
  const widths = board.map(({ column, size }) => {
    if (size === "narrow") return "36px";
    const w = saved[column.id];
    return w ? `${Math.min(COL_MAX, Math.max(COL_MIN, w))}px` : `minmax(${COL_MIN}px, 1fr)`;
  }).join(" ");
  const boardNode = el("div", { class: "desk-board", "data-scroll-key": "desk", style: `--desk-cols: ${widths}` }, board.map(({ node }) => node));
  board.forEach(({ column, size, node }, i) => {
    if (size === "narrow" || i === board.length - 1) return;
    const grip = makeGrip("desk-col-grip", `Resize ${column.title}`);
    node.append(grip);
    bindEdgeGrip(grip, node, {
      min: COL_MIN,
      max: COL_MAX,
      onWidth: (width) => {
        const next = storedWidths(WIDTHS_KEY);
        if (!Object.keys(next).length) {
          board.forEach(({ column: other, size: otherSize, node: otherNode }) => {
            if (otherSize === "wide") next[other.id] = Math.round(otherNode.getBoundingClientRect().width);
          });
        }
        next[column.id] = width;
        storeWidths(WIDTHS_KEY, next);
        const cols = board.map(({ column: other, size: otherSize }) => {
          if (otherSize === "narrow") return "36px";
          const w = next[other.id];
          return w ? `${w}px` : `minmax(${COL_MIN}px, 1fr)`;
        }).join(" ");
        boardNode.style.setProperty("--desk-cols", cols);
      },
      onReset: () => {
        const next = storedWidths(WIDTHS_KEY);
        delete next[column.id];
        storeWidths(WIDTHS_KEY, next);
        options.rerender();
      },
    });
  });
  return page(
    error ? el("div", { class: "banner bad", "aria-label": "Jobs database" },
      el("div", {}, el("strong", { text: "Jobs are not available" }), el("span", { text: ". They are kept in the platform database." })),
      el("div", { class: "mono wrap dim", text: error })) : null,
    chosen === MINE && choices.length === 1 ? note("You are on no job desk yet. An admin adds you to one.") : null,
    !error && !jobs.length ? note(chosen === MINE ? "Nothing is assigned to you." : chosen.desk ? "No jobs on this desk yet." : "No jobs yet. Make one with New job, or label an issue of a followed repository.") : null,
    jobs.length ? toolbar(jobs, columns, chosen === MINE ? null : options.user?.username ?? null, options.rerender) : null,
    boardNode);
}
