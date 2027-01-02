// The Planner page. What the planner found in the open jobs: two that ask for the same work, or one that needs another. The Planner page
// lists it all, and the alerts on the home page ask about what nobody has decided yet. The page polls it, as the sidebar counts it.
//
// Under it are the questions it answers on a schedule (planner-tasks.ts).
//
// Route: #/planner.
import { el } from "../lib/dom";
import { ago, plural, when } from "../lib/format";
import { ApiError, request } from "../lib/slots";
import { tableBox } from "../lib/table-box";
import type { Alert } from "./alerts";
import { refresh as refreshJobs } from "./job-data";
import { jobHref } from "./job-route";
import { askPlanner } from "./planner-chat";
import { scheduleButton, taskAlerts, tasksBox } from "./planner-tasks";
import type { Task } from "./planner-tasks";

type Decision = "hold" | "stop" | "dismiss";
type JobRef = { id: number; key: string; project: string; title: string; status: string };
type Finding = {
  id: number;
  kind: "duplicate" | "depends";
  /** The job a decision is about. */
  job: JobRef;
  other: JobRef;
  summary: string;
  evidence: string[];
  status: "open" | "held" | "stopped" | "dismissed" | "gone";
  decided_by: string;
  found_at: string;
  /** What the reader may do about it. */
  decisions: Decision[];
};
type Found = { off: string | null; findings: Finding[]; open: number; scanned_at: string | null; error: string; tasks: Task[]; tasks_off: string };

const POLL_MS = 15000;
const STATUS: Record<Finding["status"], string> = {
  open: "Open", held: "On hold", stopped: "Stopped", dismissed: "Turned down", gone: "No longer matters",
};
const KIND: Record<Finding["kind"], string> = { duplicate: "Duplicate", depends: "Dependency" };

let found: Found | null = null;
let problem = "";
let redraw: () => void = () => {};
let polling = false;
/** What the reader is doing about a finding, by its id. */
const acting = new Map<number, { state: "asking" | "sending" } | { state: "failed"; message: string }>();

const said = (error: unknown): string => error instanceof Error ? error.message : String(error);

async function load(): Promise<void> {
  const before = JSON.stringify([found, problem]);
  try {
    found = await request<Found>("GET", "/planner.json");
    problem = "";
  } catch (error) {
    problem = said(error); // what was found before stays on the page
  }
  if (JSON.stringify([found, problem]) === before) return;
  const badge = document.getElementById("planner-badge");
  const open = (found?.open ?? 0) + (found?.tasks.filter((task) => task.unread).length ?? 0);
  if (badge) {
    badge.hidden = open === 0;
    badge.textContent = String(open);
    badge.setAttribute("aria-label", `${plural(open, "thing")} to look at`);
  }
  redraw();
}

/** Keep the findings current from now on. `onChange` redraws the page, when it shows them. */
export function startFindings(onChange: () => void): void {
  redraw = onChange;
  if (polling) return;
  polling = true;
  void load();
  window.setInterval(() => void load(), POLL_MS);
}

const hooks = { redraw: () => redraw(), reload: load };

async function decide(finding: Finding, decision: Decision): Promise<void> {
  acting.set(finding.id, { state: "sending" });
  redraw();
  try {
    await request("POST", `/api/v1/planner/findings/${finding.id}/decision`, { decision });
    acting.delete(finding.id);
  } catch (error) {
    // Someone else was first: what the next load shows says it all.
    if (error instanceof ApiError && error.status === 404) acting.delete(finding.id);
    else acting.set(finding.id, { state: "failed", message: said(error) });
  }
  await load();
  redraw();
  refreshJobs();
}

const jobLink = (job: JobRef): HTMLElement =>
  el("a", { class: "plink", href: jobHref(job.id), title: `${job.title} (${job.project})`, text: job.key });

const claim = (f: Finding): HTMLElement => f.kind === "duplicate"
  ? el("strong", {}, jobLink(f.job), " looks like a duplicate of ", jobLink(f.other))
  : el("strong", {}, jobLink(f.job), " depends on ", jobLink(f.other));

const titles = (f: Finding): HTMLElement =>
  el("div", { class: "dim", text: `${f.job.key}: ${f.job.title} · ${f.other.key}: ${f.other.title}` });

function actions(f: Finding): HTMLElement | null {
  if (!f.decisions.length) return null;
  const now = acting.get(f.id);
  const button = (name: string, text: string, onclick: () => void, kind = ""): HTMLElement =>
    el("button", { type: "button", class: `btn ${kind}`.trim(), disabled: now?.state === "sending", "data-focus": `finding:${f.id}:${name}`, text, onclick });
  const ask = (state: "asking" | null) => (): void => {
    if (state) acting.set(f.id, { state });
    else acting.delete(f.id);
    redraw();
  };
  const failed = now?.state === "failed" ? el("span", { class: "error", role: "alert", text: `Not done: ${now.message}` }) : null;
  if (now?.state === "asking") {
    return el("div", { class: "pf-actions" },
      // Cancel takes the place of the button that asked, so the focus lands on it and not on the one that stops.
      el("span", { text: `Stop ${f.job.key} as a duplicate of ${f.other.key}? It cannot be started again.` }),
      button("stop-yes", `Stop ${f.job.key}`, () => void decide(f, "stop"), "danger"),
      button("stop", "Cancel", ask(null)));
  }
  const may = (decision: Decision): boolean => f.decisions.includes(decision);
  const question = f.kind === "duplicate"
    ? `Is ${f.job.key} really a duplicate of ${f.other.key}? What should I do with it?`
    : `Does ${f.job.key} really depend on ${f.other.key}? What should I do with it?`;
  return el("div", { class: "pf-actions" },
    may("hold") ? button("hold", `Hold ${f.job.key} until ${f.other.key} is done`, () => void decide(f, "hold")) : null,
    may("stop") ? button("stop", `Stop ${f.job.key}`, ask("asking")) : null,
    may("dismiss") ? button("dismiss", f.kind === "duplicate" ? "Not a duplicate" : "No, it does not", () => void decide(f, "dismiss")) : null,
    button("ask", "Ask the planner", () => askPlanner(question)),
    failed);
}

/** The answers to the reader's scheduled questions that they have not read, as the home page's alerts. */
export const scheduledAlerts = (): Alert[] => taskAlerts(found?.tasks ?? [], hooks);

/** What the planner found that nobody has decided about, as the home page's alerts. */
export function findingAlerts(): Alert[] {
  return (found?.findings ?? []).filter((f) => f.status === "open").map((f) => ({
    key: `finding:${f.id}`,
    tag: KIND[f.kind],
    text: [claim(f), el("span", { class: "alert-why", title: `${f.job.key}: ${f.job.title} · ${f.other.key}: ${f.other.title}`, text: f.summary })],
    actions: actions(f),
  }));
}

function row(f: Finding): HTMLElement {
  return el("tr", {},
    el("td", { class: "wrap" }, claim(f), titles(f), el("div", { text: f.summary }),
      f.evidence.length ? el("details", {}, el("summary", { class: "dim", text: "Why" }), el("ul", { class: "pf-evidence" }, f.evidence.map((text) => el("li", { text })))) : null,
      actions(f)),
    el("td", { text: KIND[f.kind] }),
    el("td", {}, el("span", { class: `chip ${f.status === "open" ? "wait" : "off"}`, text: STATUS[f.status] }),
      f.decided_by ? el("div", { class: "dim", text: `by ${f.decided_by}` }) : null),
    el("td", { title: when(f.found_at), text: ago(f.found_at) }));
}

export function plannerView(): HTMLElement[] {
  const head = el("div", { class: "head" }, el("div", {}, el("h1", { text: "Planner" }),
    el("p", { class: "sub", text: "It compares the open jobs when one is new or has moved, and asks about those that are duplicates or depend on each other. It also answers your questions on a schedule. It changes nothing by itself." })),
    found && !found.tasks_off ? scheduleButton() : null);
  if (!found) return [head, el("p", { class: problem ? "error" : "dim", text: problem ? `Could not load what the planner has: ${problem}` : "Loading…" })];
  const notes = [
    found.off ? el("div", { class: "notice", text: `The planner does not look for anything: ${found.off}.` }) : null,
    found.error ? el("div", { class: "notice" }, el("span", { class: "error", text: `The last scan failed: ${found.error}` })) : null,
    found.off ? null : el("p", { class: "dim", title: when(found.scanned_at), text: found.scanned_at ? `${found.error ? "The last one that worked was" : "Last scan"} ${ago(found.scanned_at)}.` : "No scan yet. The first one runs when there are two open jobs." }),
  ];
  const box = tableBox<Finding>({
    id: "findings", title: "Findings", items: found.findings, rerender: redraw, paged: true, empty: "Nothing found in the jobs you see.",
    text: (f) => `${f.job.key} ${f.job.title} ${f.other.key} ${f.other.title} ${f.summary}`,
    picks: [
      { key: "status", label: "Status", all: "Any status", values: (f) => [STATUS[f.status]] },
      { key: "kind", label: "Kind", all: "Any kind", values: (f) => [KIND[f.kind]] },
      { key: "project", label: "Project", all: "All projects", values: (f) => [f.job.project, f.other.project] },
    ],
    table: (shown) => el("div", { class: "scroll" }, el("table", { class: "jobs" },
      el("thead", {}, el("tr", {}, ["Finding", "Kind", "Status", "Found"].map((text) => el("th", { scope: "col", text })))),
      el("tbody", {}, shown.map(row)))),
  });
  return [head, ...tasksBox(found.tasks, found.tasks_off, hooks), ...notes, box].filter((node) => node !== null);
}
