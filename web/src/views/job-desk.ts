// Job desk, the home page: jobs as cards on a board, in a column by their status.
//
// A desk is some projects a user is on (see desks.ts); the organization's admin also has "All jobs", and everyone
// signed in has "Assigned to me", which is their jobs from every desk. The address says which is open
// (#/overview/<id>, /all or /mine), and the browser remembers the last one. Who manages a desk adds and removes its
// users here.
//
// Nothing is dragged: a worker or a person's answer moves a job, and the card moves at the next refresh. A dot says
// what a job is doing, and only the dot of a job a worker holds right now blinks.
//
// What the reader chose (search, filters, the open menu) is kept here, so a redraw keeps it.
import { el, svg } from "../lib/dom";
import { ago, plural, when } from "../lib/format";
import type { User } from "../lib/session";
import { searchIcon } from "../lib/table-box";
import { decisionLine, displayStatus, failure, issueLink, issueText, jobLabel, prLink } from "./job-common";
import * as data from "./job-data";
import type { Job } from "./job-data";
import type { Desk, DeskListing } from "./desks";
import { jobHref } from "./job-route";

type Options = {
  rerender: () => void;
  /** What is wrong with the projects in view, shown above the board. */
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
const DESK_KEY = "mfactory.desk";

/** One way a column's cards differ, offered in its filter menu. */
type Group = { label: string; of: (job: Job) => string };
type Column = {
  id: string;
  title: string;
  holds: (job: Job) => boolean;
  groups: Group[];
  /** A column of finished jobs: the latest to finish first, and only some of them until asked. */
  finished?: boolean;
};

const PAGE = 10;

/** What a job is doing, in the word beside its dot. */
function state(job: Job): string {
  const shown = displayStatus(job);
  if (shown === "blocked") return job.working ? "Retrying" : "Blocked";
  if (shown === "running") return job.working ? "Working" : "Queued";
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
  { id: "waiting", title: "Waiting", holds: (job) => job.status === "waiting", groups: [byStep] },
  { id: "done", title: "Done", holds: (job) => job.status === "done", groups: [byFinished], finished: true },
  {
    id: "stopped", title: "Stopped", holds: (job) => job.status === "failed" || job.status === "rejected",
    groups: [{ label: "Result", of: state }, byFinished], finished: true,
  },
];

// ---- what the reader chose ----
const top = { query: "", team: "", project: "", pipe: "", tracker: "", assignee: "" };
/** The desk whose users are shown, by its key. */
let peopleOf = "";
/** Per column, what is ticked in each group of its menu. */
const ticked = new Map<string, Map<string, Set<string>>>();
const more = new Set<string>();
let openMenu = "";
let listening = false;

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
function card(job: Job): HTMLElement {
  const now = state(job);
  const href = jobHref(job.id);
  return el("article", {
    class: "desk-card",
    onclick: (ev: Event) => {
      if (!(ev.target as Element).closest("a")) location.hash = href;
    },
  },
    el("div", { class: "desk-card-top" },
      el("span", { text: jobLabel(job) }),
      el("span", { title: when(job.finished_at ?? job.created_at), text: ago(job.finished_at ?? job.created_at) })),
    el("a", { class: "desk-card-title", href, "data-focus": `desk:job:${job.id}`, text: job.title }),
    el("div", { class: "desk-state" }, dot(DOT[now]), job.step === job.status ? now : `${now} · ${job.step}`),  // a finished job's step only repeats its status
    job.note ? el("p", { class: "desk-note", text: job.note }) : null,
    job.assignee || job.team || job.decided ? el("div", { class: "desk-people" },
      job.assignee ? el("span", { class: "chip assignee", title: "Assignee", text: job.assignee_name }) : null,
      job.team ? el("span", { class: "chip", title: "Team", text: job.team }) : null,
      job.decided ? decisionLine(job.decided.outcome, job.decided.by, job.decided.by_name) : null) : null,
    el("div", { class: "desk-links" },
      issueLink(job), prLink(job),
      job.status === "waiting" ? el("span", { class: "desk-answer", text: "Answer →" }) : null));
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

function columnNode(column: Column, jobs: Job[], rerender: () => void): HTMLElement {
  const mine = jobs.filter(column.holds);
  const at = (job: Job): number => new Date((column.finished && job.finished_at) || job.created_at).getTime();
  const shown = mine
    .filter((job) => column.groups.every((group) => {
      const picked = chosen(column.id, group.label);
      return !picked.size || picked.has(group.of(job));
    }))
    .sort((a, b) => at(b) - at(a));
  const rows = column.finished && !more.has(column.id) ? shown.slice(0, PAGE) : shown;
  const picked = ticks(column.id);
  const list = menu(column, mine, rerender);
  const open = list !== null && openMenu === column.id;
  return el("section", { class: "desk-col", "aria-label": column.title },
    el("div", { class: "desk-col-head" },
      dot(column.id),
      el("h2", { text: column.title }),
      el("span", { class: "desk-n", text: picked.length ? `${shown.length} of ${mine.length}` : String(mine.length) }),
      list ? quietButton({
        class: `desk-filter${picked.length ? " on" : ""}`, title: "Filter",
        "aria-label": `Filter ${column.title}${picked.length ? ", active" : ""}`,
        "aria-haspopup": "menu", "aria-expanded": String(open), "data-focus": `desk:filter:${column.id}`,
        onclick: () => {
          openMenu = open ? "" : column.id;
          rerender();
        },
      }, lineIcon("M2 4.5h12M4.5 8h7M7 11.5h2", "desk-filter-ico")) : null),
    picked.length ? el("div", { class: "desk-picked" }, picked.map(({ group, value }) => quietButton({
      "aria-label": `Remove the filter ${value}`, "data-focus": `desk:picked:${column.id}:${value}`,
      onclick: () => {
        toggle(column.id, group, value);
        rerender();
      },
    }, `${value} ×`))) : null,
    open ? list : null,
    rows.map(card),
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

function remembered(): string {
  try {
    return localStorage.getItem(DESK_KEY) ?? "";
  } catch {
    return "";
  }
}

/** The desk the address names, else the last one opened, else the first. */
function chooseDesk(choices: Choice[]): Choice | null {
  const asked = location.hash.replace(/^#\/?/, "").split("/")[1] ?? "";
  const found = [asked, remembered()].map((key) => choices.find((c) => c.key === key)).find(Boolean) ?? choices[0] ?? null;
  if (!found) return null;
  if (found.key !== shownDesk) {
    // What narrowed one desk's board means nothing on another.
    if (shownDesk) clearFilters();
    shownDesk = found.key;
    more.clear();
    openMenu = "";
    try {
      localStorage.setItem(DESK_KEY, found.key);
    } catch {
      // the choice is then only in the address
    }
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
function clearFilters(): void {
  Object.assign(top, { query: "", team: "", project: "", pipe: "", tracker: "", assignee: "" });
  ticked.clear();
}

const trackerOf = (job: Job): string => job.issue?.source ?? "manual";

const PICKS = [
  { key: "team", label: "Team", all: "all teams", of: (job: Job) => job.team },
  { key: "project", label: "Project", all: "all projects", of: (job: Job) => job.project },
  { key: "pipe", label: "Pipe", all: "all pipes", of: (job: Job) => job.pipe },
  { key: "tracker", label: "Tracker", all: "all trackers", of: trackerOf },
] as const;

function matches(job: Job): boolean {
  const q = top.query.trim().toLowerCase();
  if (!PICKS.every((pick) => !top[pick.key] || pick.of(job) === top[pick.key])) return false;
  if (top.assignee && (job.assignee || NOBODY) !== top.assignee) return false;
  return !q || [jobLabel(job), issueText(job.issue), job.title, job.step, job.note, job.team, job.assignee_name, job.decided?.by_name ?? ""].some((t) => t.toLowerCase().includes(q));
}

function assigneePick(jobs: Job[], me: string, rerender: () => void): HTMLElement {
  const others = new Map(jobs.filter((j) => j.assignee && j.assignee !== me).map((j) => [j.assignee, j.assignee_name]));
  if (top.assignee && ![me, NOBODY].includes(top.assignee) && !others.has(top.assignee)) others.set(top.assignee, top.assignee);
  const options = [["", "anyone"], [me, "assigned to me"], [NOBODY, "unassigned"], ...[...others].sort((a, b) => a[1].localeCompare(b[1]))];
  return el("select", {
    class: "tbox-select", "aria-label": "Assignee", title: "Assignee", "data-focus": "desk-assignee",
    onchange: (ev: Event) => {
      top.assignee = (ev.target as HTMLSelectElement).value;
      rerender();
    },
  }, options.map(([value, text]) => el("option", { value, text, selected: top.assignee === value })));
}

/** `me` is null where the assignee is no choice: without sign-in, and on "Assigned to me". */
function toolbar(jobs: Job[], me: string | null, rerender: () => void): HTMLElement {
  const active = top.query !== "" || top.assignee !== "" || PICKS.some((pick) => top[pick.key]) || COLUMNS.some((c) => ticks(c.id).length);
  return el("div", { class: "desk-tools" },
    el("label", { class: "tbox-search" }, searchIcon(),
      el("input", {
        type: "search", class: "tbox-input", placeholder: "Search jobs", value: top.query, "aria-label": "Search jobs",
        "data-focus": "desk-search",
        oninput: (ev: Event) => {
          top.query = (ev.target as HTMLInputElement).value;
          rerender();
        },
      })),
    me === null ? null : assigneePick(jobs, me, rerender),
    PICKS.map((pick) => {
      const values = [...new Set([...jobs.map(pick.of), ...(top[pick.key] ? [top[pick.key]] : [])])].filter(Boolean).sort();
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
    { kind: "waiting", n: count((job) => job.status === "waiting"), text: "waiting for a person" },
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
  const page = (...kids: (HTMLElement | null)[]): HTMLElement[] => [el("div", { class: "desk" }, head, options.problems, people, kids)];
  const note = (...kids: (Node | string)[]): HTMLElement => el("p", { class: "dim" }, ...kids);
  if (listed?.state === "failed") return page(el("p", { class: "error", text: `Could not load your desks: ${listed.message}` }));
  if (listed?.state === "loading") return page(note("Loading…"));
  if (!chosen || !slot) {
    return page(note("You are on no job desk yet. An admin adds you to one. Everything you may see is on the ",
      el("a", { href: "#/jobs", text: "Jobs page" }), "."));
  }
  if (chosen.desk && !chosen.desk.projects.length) {
    return page(note("This desk has no projects yet. ", el("a", { href: "#/config/desks", text: "Job desks" }), "."));
  }
  if (slot.state === "loading") return page(note("Loading…"));
  if (slot.state === "failed") return page(el("p", { class: "error", text: `Could not load jobs: ${slot.message}` }));
  const { error } = slot.data;
  const shown = jobs.filter(matches);
  return page(
    error ? el("div", { class: "banner bad", "aria-label": "Jobs database" },
      el("div", {}, el("strong", { text: "Jobs are not available" }), el("span", { text: ". They are kept in the platform database." })),
      el("div", { class: "mono wrap dim", text: error })) : null,
    chosen === MINE && choices.length === 1 ? note("You are on no job desk yet. An admin adds you to one.") : null,
    !error && !jobs.length ? note(chosen === MINE ? "Nothing is assigned to you." : chosen.desk ? "No jobs on this desk yet." : "No jobs yet. Make one with New job, or label an issue of a followed repository.") : null,
    jobs.length ? toolbar(jobs, chosen === MINE ? null : options.user?.username ?? null, options.rerender) : null,
    el("div", { class: "desk-board", "data-scroll-key": "desk" }, COLUMNS.map((column) => columnNode(column, shown, options.rerender))));
}
