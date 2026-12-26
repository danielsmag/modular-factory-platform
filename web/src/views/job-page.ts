// One job, as Airflow 3 shows a run: its graph, and what happened in each step, in a table below.
//
// Nothing else is on the page. Picking a step (in the graph or in the table) opens a panel beside it with the step's
// trace, its answer box, its files and its details (step-panel.ts). The job's files are in the second sidebar.
import { dagLegend, dagView } from "../lib/dag";
import { el } from "../lib/dom";
import { ago, between, plural, tokensShort, when } from "../lib/format";
import { layoutClass, noPanel } from "../lib/side-panel";
import { drawTraces } from "../lib/trace-view";
import { byPerson, byText, failure, issueLink, jobLabel, notice, prLink, statusPill, tokenTotal, whoText } from "./job-common";
import * as data from "./job-data";
import type { Graph, JobDetail, Slot } from "./job-data";
import { filesSidebarOpen, setFilesSidebarOpen } from "./job-files";
import { detailsHref, go, jobHref, stepHref } from "./job-route";
import type { Panel } from "./job-route";
import { secondsAt, visitsOf } from "./job-visits";
import type { Visit } from "./job-visits";
import { jobPanel, liveSince, stepPanel, visitPill } from "./step-panel";

type NodeState = { state: "success" | "running" | "waiting" | "skipped" | "rejected" | "failed" | "none" | "disabled"; visits: string[]; seconds: number };

/** What the pipe's graph shows of the job: each step coloured by what happened in it, and each edge by how often. */
function graphOf(job: JobDetail, visits: Visit[]): { states: Record<string, NodeState>; taken: Record<string, number> } {
  const graph: Graph = job.graph;
  const states: Record<string, NodeState> = {};
  const taken: Record<string, number> = {};
  for (const step of graph.steps) states[step.name] = { state: step.enabled ? "none" : "disabled", visits: [], seconds: 0 };
  for (const entry of job.history) {
    states[entry.step] ??= { state: "none", visits: [], seconds: 0 };
    states[entry.step].state = entry.skipped ? "skipped" : entry.to === "rejected" ? "rejected" : "success";
    states[entry.step].visits.push(entry.at);
    if (entry.outcome) taken[`${entry.step}.${entry.outcome}`] = (taken[`${entry.step}.${entry.outcome}`] ?? 0) + 1;
  }
  // A step that went wrong in a try the job then went on from is shown as it ended; only the last visit of the step says more.
  for (const step of Object.keys(states)) states[step].seconds = secondsAt(visits, step);
  if (job.status === "running" || job.status === "waiting") {
    states[job.step] = { ...(states[job.step] ?? { visits: [], seconds: 0 }), state: job.status === "waiting" ? "waiting" : "running" };
  } else {
    states[job.step] = { state: job.status === "done" ? "success" : job.status, visits: [job.finished_at ?? job.created_at], seconds: 0 };
  }
  return { states, taken };
}

/** The graph. A step in it opens that step's panel; an end state opens the job's. */
function graphPanel(job: JobDetail, visits: Visit[], panel: Panel | null): HTMLElement {
  const { states, taken } = graphOf(job, visits);
  const known = new Set(job.graph.steps.map((s) => s.name));
  return el("div", { class: "panel pipe-graph" },
    dagView(job.graph, {
      states, taken, zoomKey: `job:${job.id}`, label: `Pipe ${job.pipe} for job ${job.id}`,
      selected: panel?.kind === "step" ? panel.step : null,
      onSelect: (name: string) => go(known.has(name) ? stepHref(job.id, name) : detailsHref(job.id)),
    }),
    dagLegend(true));
}

/** The rows of the history, newest first: each time the job was at a step, whoever did it. */
function historyPanel(job: JobDetail, visits: Visit[], panel: Panel | null): HTMLElement {
  const shown = panel?.kind === "step"
    ? visits.filter((v) => v.step === panel.step && (panel.run ? v.run?.id === panel.run : panel.visit ? v.number === panel.visit : true)).pop() ?? null
    : null;
  const rows = [...visits].reverse();
  const open = (v: Visit): void => go(stepHref(job.id, v.step, { run: v.run?.id ?? null, visit: v.run ? null : v.number }));
  return el("div", { class: "panel flush history" },
    el("div", { class: "panel-title" }, el("h3", { text: "History" }), el("span", { class: "dim", text: plural(visits.length, "visit") })),
    rows.length
      ? el("div", { class: "scroll" }, el("table", { class: "jobs" },
        el("thead", {}, el("tr", {}, ["Step", "State", "Outcome", "Went to", "By", "Started", "Ended", "Duration", "Tokens", "Why"].map((t) => el("th", { scope: "col", text: t })))),
        el("tbody", {}, rows.map((v) => el("tr", {
          class: `link${v === shown ? " on" : ""}${v.state === "skipped" ? " dim" : ""}`, tabindex: 0, "data-focus": `visit:${v.key}`, "aria-selected": String(v === shown),
          onclick: (ev: Event) => {
            if (!(ev.target as HTMLElement).closest("a")) open(v);
          },
          onkeydown: (ev: KeyboardEvent) => {
            if (ev.key === "Enter" && ev.target === ev.currentTarget) open(v);
          },
        },
        el("td", { class: "mono nowrap" }, v.step, v.number > 1 || v.run ? el("span", { class: "dim", title: `Visit ${v.number}${v.run ? `, try ${v.run.attempt}` : ""}`, text: ` ·${v.number}${v.run ? `.${v.run.attempt}` : ""}` }) : null),
        el("td", { class: "nowrap" }, visitPill(v.state)),
        el("td", { class: "mono", text: v.entry ? v.entry.outcome ?? "escalated" : v.run?.outcome ?? "" }),
        el("td", { class: "mono", text: v.entry?.to ?? "" }),
        el("td", { text: v.entry ? byText(v.entry) : v.run ? `agent:${v.run.agent}` : "" }),
        el("td", { class: "dim nowrap", title: when(v.started), text: v.started ? ago(v.started) : "" }),
        el("td", { class: "dim nowrap", title: when(v.ended), text: v.ended ? ago(v.ended) : "" }),
        el("td", { class: "mono nowrap" }, v.ended ? between(v.started, v.ended) : v.started ? liveSince(v.started) : ""),
        el("td", { class: "mono", title: v.usage ? `${v.usage.input_tokens.toLocaleString()} read, ${v.usage.output_tokens.toLocaleString()} written` : "", text: v.usage ? tokensShort(tokenTotal(v.usage)) : "" }),
        el("td", { class: "wrap", text: v.entry ? (v.entry.skipped ? "switched off" : v.entry.reason) : v.run?.error ?? "" }))))))
      : el("p", { class: "dim job-empty", text: "The job has not left its first step." }));
}

/** The job, and what it is doing now, in a line under its title. */
function summaryLine(job: JobDetail, visits: Visit[]): HTMLElement {
  const issue = issueLink(job);
  const pull = prLink(job);
  const spent = job.runs.reduce((sum, r) => sum + tokenTotal(r.usage), 0) || job.history.reduce((sum, h) => sum + tokenTotal(h.usage), 0);
  return el("p", { class: "sub job-meta" },
    el("span", { class: "mono", text: jobLabel(job) }),
    job.team ? [" · team ", el("span", { class: "mono", text: job.team })] : null,
    " · pipe ", el("span", { class: "mono", text: job.pipe }),
    " · at ", el("span", { class: "mono", text: job.step }),
    " · ", job.finished_at ? `took ${between(job.created_at, job.finished_at)}` : ["running for ", liveSince(job.created_at)],
    ` · made ${ago(job.created_at)}`,
    spent ? ` · ${tokensShort(spent)} tokens` : null,
    visits.length ? ` · ${plural(visits.length, "visit")}` : null,
    issue ? [" · from ", issue] : null, pull ? [" · ", pull] : null);
}

function assigneeSelect(job: JobDetail): HTMLElement | null {
  if (!job.assignable.length) return null;
  const people = [...job.assignable];
  // Who has the job stays listed after they stop seeing its project.
  if (job.assignee && !people.some((p) => p.username === job.assignee)) people.push({ username: job.assignee, name: job.assignee_name });
  return el("select", {
    class: "tbox-select", "aria-label": "Assignee", title: "Assignee", "data-focus": "job-assignee",
    disabled: data.pendingOf(`assign:${job.id}`)?.state === "sending",
    onchange: (ev: Event) => void data.assign(job.id, (ev.target as HTMLSelectElement).value),
  }, el("option", { value: "", text: "Unassigned", selected: !job.assignee }),
  people.map((p) => el("option", { value: p.username, text: p.name, selected: p.username === job.assignee })));
}

function waitingBanner(job: JobDetail): HTMLElement | null {
  if (!byPerson(job) || !(job.status === "running" || job.status === "waiting") || !job.outcomes.length) return null;
  return el("div", { class: "banner wait", role: "status" },
    el("div", {}, el("strong", { text: `Waiting for ${whoText(job.who) || "a person"}` }), ` at ${job.step}.`,
      job.ask ? ` ${job.ask.trim()}` : null),
    el("button", { type: "button", class: "btn primary", "data-focus": "answer-open", text: "Answer", onclick: () => go(stepHref(job.id, job.step, { tab: "answer" })) }));
}

/** The page of one job. */
export function jobPage(slot: Slot<JobDetail>, id: number, panel: Panel | null, redraw: () => void): HTMLElement[] {
  const crumbs = el("nav", { class: "crumbs", "aria-label": "Breadcrumb" },
    el("a", { href: "#/jobs", text: "Jobs" }), el("span", { class: "dim", text: " / " }),
    el("span", { class: "mono", text: slot.state === "ready" ? jobLabel(slot.data) : `#${id}` }));
  if (panel === null || slot.state !== "ready") noPanel();
  if (slot.state === "loading") return drawTraces(() => [crumbs, el("p", { class: "dim", text: "Loading…" })]);
  if (slot.state === "failed") {
    return drawTraces(() => [crumbs, slot.status === 404 ? notice(`There is no job ${id}.`) : el("p", { class: "error", text: `Could not load job ${id}: ${slot.message}` })]);
  }
  const job = slot.data;
  return drawTraces(() => {
    const visits = visitsOf(job);
    const aside = panel === null ? null : panel.kind === "step" ? stepPanel(job, panel, visits, { redraw }) : jobPanel(job, { redraw });
    const main = el("div", { class: "job-main" },
      crumbs,
      el("div", { class: "head agent-head" },
        el("div", {}, el("div", { class: "pipe-title" }, el("h1", { text: job.title }), statusPill(job)), summaryLine(job, visits)),
        el("div", { class: "job-actions" },
          assigneeSelect(job),
          filesSidebarOpen() ? null : el("button", { type: "button", class: "btn", "data-focus": "files-open", text: "Files", onclick: () => {
            setFilesSidebarOpen(true);
            redraw();
          } }),
          el("button", { type: "button", class: "btn", "aria-pressed": String(panel?.kind === "job"), "data-focus": "job-details", text: "Details",
            onclick: () => go(panel?.kind === "job" ? jobHref(job.id) : detailsHref(job.id), true) }))),
      failure(`assign:${job.id}`, "The job was not assigned"),
      job.note ? el("div", { class: "notice", role: "status" }, el("strong", { text: job.status === "running" ? "Not moving: " : "Note: " }), job.note) : null,
      job.issue_note ? el("div", { class: "notice", role: "status" }, el("strong", { text: "Ticket not moved: " }), job.issue_note) : null,
      waitingBanner(job),
      graphPanel(job, visits, panel),
      historyPanel(job, visits, panel));
    return [el("div", { class: `${aside ? layoutClass() : "job-layout"}${aside ? " has-panel" : ""}` }, main, aside)];
  });
}
