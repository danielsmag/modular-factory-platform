// The panel that opens beside a job's graph when a step is picked: what the agent did (Trace), the answer box of a step a
// person does (Answer), the files the step wrote (Files), and when it ran and how it went (Details).
//
// Which step, which try, and which tab are in the address (see job-route.ts), so the panel is only drawn from them.
import { el } from "../lib/dom";
import { ago, between, tokensShort, usd, when } from "../lib/format";
import { mdMode, mdModeBar, mdPreview } from "../lib/markdown-view";
import { sidePanel } from "../lib/side-panel";
import { traceView } from "../lib/trace-view";
import { byText, byPerson, decisionLine, issueAuthor, issueName, statusPill, tokenTotal } from "./job-common";
import type { GraphStep, JobDetail } from "./job-data";
import { filesOf, stepFiles } from "./job-files";
import { replyPanel } from "./job-reply";
import { go, jobHref, stepHref } from "./job-route";
import type { Panel, StepTab } from "./job-route";
import { pickVisit, visitName, visitsTo, VISIT_LABEL } from "./job-visits";
import type { Visit, VisitState } from "./job-visits";

type Deps = { redraw: () => void };
type StepPanel = Extract<Panel, { kind: "step" }>;

export const VISIT_CLASS: Record<VisitState, string> = {
  rejected: "st-rejected",
  running: "st-running",
  waiting: "st-waiting",
  success: "st-success",
  skipped: "st-skipped",
  failed: "st-failed",
  dropped: "st-retry",
};

/** A visit's state in a pill. */
export function visitPill(state: VisitState | null): HTMLElement {
  return el("span", { class: `pill ${state ? VISIT_CLASS[state] : "st-none"}` }, el("i", { class: "dot" }), state ? VISIT_LABEL[state] : "not reached");
}

const TAB_LABEL: Record<StepTab, string> = { trace: "Trace", answer: "Answer", files: "Files", details: "Details" };

/** A live clock from a stamp, kept current by the page's one-second tick. */
export function liveSince(stamp: string): HTMLElement {
  return el("span", { "data-age": stamp, "data-age-kind": "clock", text: between(stamp, null) });
}

type Row = [string, Node | string | null | undefined | false];

/** Key and value pairs, the empty ones left out. */
export function kv(rows: Row[]): HTMLElement {
  return el("dl", { class: "kv sp-kv" }, rows.filter((r): r is [string, Node | string] => !!r[1]).flatMap(([k, v]) => [el("dt", { text: k }), el("dd", {}, v)]));
}

const mono = (text: string): HTMLElement => el("span", { class: "mono", text });
const stamped = (stamp: string | null): Node | null => (stamp ? el("span", { title: when(stamp), text: `${when(stamp)} (${ago(stamp)})` }) : null);

function tabBar(job: JobDetail, step: string, tabs: StepTab[], current: StepTab, keep: { run: number | null; visit: number | null }): HTMLElement {
  const pick = (tab: StepTab): void => go(stepHref(job.id, step, { ...keep, tab }), true);
  return el("div", {
    class: "sp-tabs", role: "tablist", "aria-label": "Step",
    onkeydown: (ev: KeyboardEvent) => {
      const at = tabs.indexOf(current);
      const next = ev.key === "ArrowRight" ? tabs[(at + 1) % tabs.length] : ev.key === "ArrowLeft" ? tabs[(at + tabs.length - 1) % tabs.length] : ev.key === "Home" ? tabs[0] : ev.key === "End" ? tabs[tabs.length - 1] : null;
      if (next) {
        ev.preventDefault();
        pick(next);
      }
    },
  }, tabs.map((tab) => el("button", {
    type: "button", role: "tab", id: `sp-tab-${tab}`, "aria-selected": String(tab === current), "aria-controls": "sp-body", tabindex: tab === current ? 0 : -1,
    "data-focus": `sptab:${tab}`, text: TAB_LABEL[tab], onclick: () => pick(tab),
  })));
}

/** The picker of a step's tries, like Airflow's: "Visit 2 · try 1 · failed". Only when there is more than one. */
function picker(job: JobDetail, step: string, visits: Visit[], shown: Visit | null, tab: StepTab): HTMLElement | null {
  if (visits.length < 2) return null;
  return el("select", {
    class: "sp-pick", "aria-label": "Which time the job was at this step", "data-focus": "sp-visit",
    onchange: (ev: Event) => {
      const chosen = visits[Number((ev.target as HTMLSelectElement).value)];
      go(stepHref(job.id, step, { run: chosen.run?.id ?? null, visit: chosen.run ? null : chosen.number, tab }), true);
    },
  }, visits.map((v, at) => el("option", { value: String(at), selected: v === shown, text: visitName(v) })));
}

function edgesTable(step: GraphStep): HTMLElement | null {
  if (!step.edges.length) return null;
  return el("div", { class: "sp-section" },
    el("h3", { text: "Outcomes" }),
    el("table", { class: "mini" },
      el("thead", {}, el("tr", {}, ["Outcome", "Goes to", "Limit"].map((t) => el("th", { scope: "col", text: t })))),
      el("tbody", {}, step.edges.map((e) => el("tr", {}, el("td", { class: "mono", text: e.outcome }), el("td", { class: "mono", text: e.to }), el("td", { class: "dim", text: e.max === null ? "" : `${e.max} in a row` }))))));
}

function requestSection(job: JobDetail, redraw: () => void): HTMLElement {
  const modeKey = `job:${job.id}:request`;
  return el("div", { class: "sp-section" },
    el("div", { class: "head" }, el("h3", { text: "Request" }), job.text.trim() ? mdModeBar(modeKey, redraw) : null),
    !job.text.trim() ? el("p", { class: "dim", text: "No text." })
      : mdMode(modeKey) === "preview" ? mdPreview(job.text, { focus: "job-request", extra: "sp-md" })
        : el("pre", { class: "prompt md-source", tabindex: 0, "data-focus": "job-request", text: job.text }));
}

function detailsTab(job: JobDetail, step: GraphStep | undefined, name: string, visit: Visit | null, redraw: () => void): HTMLElement {
  const run = visit?.run ?? null;
  const entry = visit?.entry ?? null;
  const cached = visit?.usage?.cache_read_tokens ? `, ${visit.usage.cache_read_tokens.toLocaleString()} from cache` : "";
  const tokens = visit?.usage ? `${tokensShort(tokenTotal(visit.usage))} (${visit.usage.input_tokens.toLocaleString()} read${cached}, ${visit.usage.output_tokens.toLocaleString()} written)` : null;
  const cost = run?.cost_usd !== null && run?.cost_usd !== undefined ? `~${usd(run.cost_usd)}` : null;
  const at = job.step === name && job.status === "waiting";
  return el("div", { class: "sp-pad" },
    visit ? kv([
      ["Step", mono(name)],
      ["Type", step ? mono(step.type) : null],
      ["State", visitPill(visit.state)],
      ["Started", stamped(visit.started)],
      ["Ended", stamped(visit.ended)],
      ["Duration", visit.ended ? between(visit.started, visit.ended) : visit.started ? liveSince(visit.started) : null],
      ["Visit", String(visit.number)],
      ["Try", run ? String(run.attempt) : null],
      ["Agent", run ? mono(run.agent) : null],
      ["Model", run && !run.remote ? mono(run.model) : null],
      ["Remote agent", run?.remote ? mono(run.model.slice("a2a:".length)) : null],
      ["Its task", run?.status === "running" && job.with_remote ? job.note : null],
      ["Worker", run ? mono(run.worker) : null],
      ["Run", run ? mono(String(run.id)) : null],
      ["Outcome", entry ? mono(entry.outcome ?? "escalated") : run?.outcome ? mono(run.outcome) : null],
      ["Went to", entry ? mono(entry.to) : null],
      ["By", entry ? byText(entry) : null],
      ["Tokens", tokens],
      ["Cost", cost ? el("span", { title: "Estimated from the model's list price when the tokens were reported", text: cost }) : null],
      ["Reason", entry ? (entry.skipped ? "switched off" : entry.reason) : null],
      ["Error", run?.error ? el("span", { class: "bad-text", text: run.error }) : null],
      ["Waiting for", at ? (Array.isArray(job.who) ? job.who.join(", ") : job.who) : null],
      ["Asked", at ? job.ask : null],
    ]) : el("p", { class: "dim", text: "The job has not reached this step." }),
    step ? edgesTable(step) : null,
    name === job.graph.start ? requestSection(job, redraw) : null);
}

function traceTab(job: JobDetail, name: string, visit: Visit | null): HTMLElement {
  if (visit?.run) return traceView(job.id, visit.run).root;
  const worker = job.step === name && job.status === "running" && !byPerson(job);
  if (worker) {
    return el("div", { class: "sp-pad" }, el("p", { class: "dim", text: "No worker has taken this step yet. The trace starts when one does." }), job.note ? el("p", { class: "notice", text: job.note }) : null);
  }
  return el("div", { class: "sp-pad" }, el("p", { class: "dim", text: "No agent ran in this visit: a person, or another tool, did the step. Details has when and how." }));
}

/** The panel for a step. */
export function stepPanel(job: JobDetail, panel: StepPanel, visits: Visit[], deps: Deps): HTMLElement {
  const step = job.graph.steps.find((s) => s.name === panel.step);
  const mine = visitsTo(visits, panel.step);
  const visit = pickVisit(visits, panel.step, panel.run, panel.visit);
  const run = visit?.run ?? null;
  const close = (): void => go(jobHref(job.id), true);
  const answerable = job.step === panel.step && (job.status === "running" || job.status === "waiting") && job.outcomes.length > 0;
  const traceable = run !== null || (job.step === panel.step && job.status === "running" && !byPerson(job) && step?.type !== "end" && step?.type !== "jobs" && step?.type !== "checks");
  const tabs: StepTab[] = [...(traceable ? ["trace" as const] : []), ...(answerable ? ["answer" as const] : []), "files", "details"];
  const current: StepTab = panel.tab && tabs.includes(panel.tab) ? panel.tab
    : answerable && (job.status === "waiting" || job.waits_at_jobs_step) ? "answer" : traceable ? "trace" : filesOf(job, panel.step).length ? "files" : "details";
  const keep = { run: run?.id ?? null, visit: run ? null : visit?.number ?? null };

  let content: Node;
  if (!step) content = el("p", { class: "dim sp-pad", text: `This job's pipe has no step named ${panel.step}.` });
  else if (current === "trace") content = traceTab(job, panel.step, visit);
  else if (current === "answer") content = el("div", { class: "sp-pad" }, replyPanel(job) ?? el("p", { class: "dim", text: "This step takes no answer now." }));
  else if (current === "files") content = el("div", { class: "sp-pad fill" }, stepFiles(job, panel.step, panel.file, deps.redraw));
  else content = detailsTab(job, step, panel.step, visit, deps.redraw);

  return sidePanel({
    label: `Step ${panel.step}`,
    head: [
      el("h2", { class: "sp-name", text: panel.step }),
      step ? el("span", { class: "chip", text: step.type }) : null,
      visitPill(visit?.state ?? null),
      visit?.entry ? decisionLine(visit.entry.outcome, visit.entry.by, visit.entry.by_name) : null,
      picker(job, panel.step, mine, visit, current),
    ],
    body: [
      tabBar(job, panel.step, tabs, current, keep),
      el("div", { class: `sp-body${current === "trace" ? " flush" : ""}`, id: "sp-body", role: "tabpanel", "aria-labelledby": `sp-tab-${current}` }, content),
    ],
    close,
    redraw: deps.redraw,
  });
}

/** The panel for the job itself: what it is, when it ran, and the request it was made from. */
export function jobPanel(job: JobDetail, deps: Deps): HTMLElement {
  const spent = job.runs.reduce((sum, r) => sum + tokenTotal(r.usage), 0) || job.history.reduce((sum, h) => sum + tokenTotal(h.usage), 0);
  const priced = job.runs.filter((r) => r.cost_usd !== null && r.cost_usd !== undefined);
  const cost = priced.length ? priced.reduce((sum, r) => sum + (r.cost_usd ?? 0), 0) : null;
  return sidePanel({
    label: "Job details",
    head: [el("h2", { class: "sp-name", text: "Job details" }), statusPill(job)],
    body: [el("div", { class: "sp-body", id: "sp-body" }, el("div", { class: "sp-pad" },
      kv([
        ["Project", mono(job.project)],
        ["Pipe", mono(`${job.pipe} (${job.pipe_digest.slice(0, 8)})`)],
        ["Current step", mono(job.step)],
        ["Created", stamped(job.created_at)],
        ["Finished", stamped(job.finished_at)],
        ["Duration", job.finished_at ? between(job.created_at, job.finished_at) : liveSince(job.created_at)],
        ["Attempts", String(job.attempts)],
        ["Moves", String(job.history.length)],
        ["Tokens", spent ? tokensShort(spent) : null],
        ["Cost", cost === null ? null : el("span", { title: "The runs' estimates added up", text: `~${usd(cost)}` })],
        ["Branch", job.branch ? mono(job.branch) : null],
        ["Head commit", job.head_sha ? mono(job.head_sha.slice(0, 12)) : null],
        ["Pull request", job.pr ? el("a", { href: job.pr.url ?? "#", target: "_blank", rel: "noopener noreferrer", text: `#${job.pr.number}` }) : null],
        ["Issue", job.issue ? el("a", { href: job.issue.url, target: "_blank", rel: "noopener noreferrer", text: [issueName(job.issue), issueAuthor(job.issue)].filter(Boolean).join(" by ") }) : null],
        ["Note", job.note],
        ["Ticket not moved", job.issue_note],
      ]),
      requestSection(job, deps.redraw)))],
    close: () => go(jobHref(job.id), true),
    redraw: deps.redraw,
  });
}
