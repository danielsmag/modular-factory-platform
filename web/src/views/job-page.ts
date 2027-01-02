// One job, as Airflow 3 shows a run: its graph, and what happened in each step, in a table below.
//
// Nothing else is on the page. Picking a step (in the graph or in the table) opens a panel beside it with the step's
// trace, its answer box, its files and its details (step-panel.ts). The job's files are in the second sidebar.
import { dagLegend, dagView } from "../lib/dag";
import { el } from "../lib/dom";
import { ago, between, plural, tokensShort, when } from "../lib/format";
import { mdPreview } from "../lib/markdown-view";
import { layoutClass, noPanel } from "../lib/side-panel";
import { drawTraces } from "../lib/trace-view";
import { byPerson, byText, EFFORT_HELP, EFFORT_NAME, effortOptions, ended, failure, field, issueLink, jobLabel, movesItself, notice, pill, priorityChip, PRIORITY_NAME, priorityOptions, prLink, STATUS, statusPill, tokenTotal, whoText } from "./job-common";
import * as data from "./job-data";
import type { Effort, Graph, JobDetail, Priority, Slot } from "./job-data";
import { filesSidebarOpen, setFilesSidebarOpen } from "./job-files";
import { detailsHref, go, jobHref, jobKey, stepHref } from "./job-route";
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

/** Another job's key, with its project when that is not this job's. */
const keyIn = (job: JobDetail, other: { key: string; project: string }): string => other.project === job.project ? other.key : `${other.key} (${other.project})`;
const parentLabel = (job: JobDetail): string => job.parent ? keyIn(job, job.parent) : "";

/** The job, and what it is doing now, in a line under its title. */
function summaryLine(job: JobDetail, visits: Visit[]): HTMLElement {
  const issue = issueLink(job);
  const pull = prLink(job);
  const spent = job.runs.reduce((sum, r) => sum + tokenTotal(r.usage), 0) || job.history.reduce((sum, h) => sum + tokenTotal(h.usage), 0);
  return el("p", { class: "sub job-meta" },
    el("span", { class: "mono", text: jobLabel(job) }),
    " · ", el("span", { class: "mono", text: job.project }),
    job.team ? [" · team ", el("span", { class: "mono", text: job.team })] : null,
    job.parent ? [" · part of ", job.parent.id === null ? el("span", { class: "mono", text: parentLabel(job) }) : el("a", { class: "mono", href: jobHref(job.parent.id), text: parentLabel(job) })] : null,
    " · pipe ", el("span", { class: "mono", text: job.pipe }),
    " · at ", el("span", { class: "mono", text: job.step }),
    job.effort === "default" || open(job) ? null : ` · ${job.effort} effort`,
    " · ", job.finished_at ? `took ${between(job.created_at, job.finished_at)}` : ["running for ", liveSince(job.created_at)],
    ` · made ${ago(job.created_at)}`,
    spent ? ` · ${tokensShort(spent)} tokens` : null,
    visits.length ? ` · ${plural(visits.length, "visit")}` : null,
    issue ? [" · from ", issue] : null, pull ? [" · ", pull] : null);
}

/** The teams and people to pick from, chosen is `value`. Who has the job stays listed when no longer offered. */
function holderOptions(job: JobDetail, value: string, name: string): HTMLElement[] {
  const teams = job.assignable_teams.map((t) => ({ value: `team:${t.team}`, name: t.name }));
  const people = job.assignable.map((p) => ({ value: p.username, name: p.name }));
  if (value && ![...teams, ...people].some((h) => h.value === value)) (value.startsWith("team:") ? teams : people).push({ value, name });
  return ([["Teams", teams], ["People", people]] as const)
    .filter(([, found]) => found.length)
    .map(([label, found]) => el("optgroup", { label },
      found.map((h) => el("option", { value: h.value, text: h.name, selected: h.value === value }))));
}

/** Sign-in is on: there is someone to give the job to. */
const canHold = (job: JobDetail): boolean => job.assignable.length + job.assignable_teams.length > 0;

function assigneeSelect(job: JobDetail): HTMLElement | null {
  if (!canHold(job)) return null;
  return el("select", {
    class: "tbox-select", "aria-label": "Assignee", title: "Assignee", "data-focus": "job-assignee",
    disabled: data.pendingOf(`assign:${job.id}`)?.state === "sending",
    onchange: (ev: Event) => void data.assign(job.id, (ev.target as HTMLSelectElement).value),
  }, el("option", { value: "", text: "Unassigned", selected: !job.assignee }),
  holderOptions(job, job.assignee, job.assignee_name));
}

/** How urgent the job is. Anyone who sees it may change that, until it has finished. */
function prioritySelect(job: JobDetail): HTMLElement | null {
  if (!open(job)) return null;
  return el("select", {
    class: "tbox-select", "aria-label": "Priority", title: "Priority", "data-focus": "job-priority",
    disabled: data.pendingOf(`priority:${job.id}`)?.state === "sending",
    onchange: (ev: Event) => void data.prioritize(job.id, (ev.target as HTMLSelectElement).value as Priority),
  }, priorityOptions(job.priority, "Priority: "));
}

/** How hard its agents think, changed as the priority is. */
function effortSelect(job: JobDetail): HTMLElement | null {
  if (!open(job)) return null;
  return el("select", {
    class: "tbox-select", "aria-label": "Effort", title: `${EFFORT_HELP} It counts from the next run.`, "data-focus": "job-effort",
    disabled: data.pendingOf(`effort:${job.id}`)?.state === "sending",
    onchange: (ev: Event) => void data.setEffort(job.id, (ev.target as HTMLSelectElement).value as Effort),
  }, effortOptions(job.effort, "Effort: "));
}

/** What is typed about one job's wait, kept across redraws. */
function waitDraft(job: JobDetail): typeof data.drafts.wait {
  const draft = data.drafts.wait;
  if (draft.jobId !== job.id) Object.assign(draft, { jobId: job.id, open: false, to: "", reason: "", note: "" });
  return draft;
}

const open = (job: JobDetail): boolean => job.status === "running" || job.status === "waiting";

function waitButton(job: JobDetail, redraw: () => void): HTMLElement | null {
  if (!open(job) || job.waiting_for) return null;
  const draft = waitDraft(job);
  return el("button", { type: "button", class: "btn", "aria-expanded": String(draft.open), "data-focus": "job-wait", text: "Wait for…", onclick: () => {
    draft.open = !draft.open;
    redraw();
  } });
}

/** The open jobs this one can wait for: not itself, and not one that waits for it. */
function jobOptions(job: JobDetail, value: string): HTMLElement | null {
  const listed = data.listing();
  if (listed.state !== "ready") return null;
  const found = listed.data.jobs.filter((other) => (other.status === "running" || other.status === "waiting")
    && other.id !== job.id && other.waiting_for !== `job:${job.id}`);
  if (!found.length) return null;
  return el("optgroup", { label: "Jobs" }, found.map((other) =>
    el("option", { value: `job:${other.id}`, text: `${jobLabel(other)} (${other.project}) ${other.title}`, selected: value === `job:${other.id}` })));
}

/** The form that makes the job wait for a team, a person or another job. */
function waitForm(job: JobDetail, redraw: () => void): HTMLElement | null {
  const draft = waitDraft(job);
  if (!draft.open || !open(job) || job.waiting_for) return null;
  const sending = data.pendingOf(`wait:${job.id}`)?.state === "sending";
  // A job says by itself what is waited for; a team or a person has to be told.
  const ready = (): boolean => !sending && draft.to !== "" && (draft.to.startsWith("job:") || draft.reason.trim() !== "");
  const send = el("button", { type: "button", class: "btn primary", disabled: !ready(), "data-focus": "job-wait-send", text: "Wait", onclick: async () => {
    if (await data.wait(job.id, draft.to, draft.reason.trim())) Object.assign(draft, { open: false, to: "", reason: "" });
    redraw();
  } });
  return el("div", { class: "panel conn-form" },
    el("h3", { text: "Wait for" }),
    el("div", { class: "conn-grid" },
      field("Who or what", el("select", {
        "data-focus": "job-wait-to",
        onchange: (ev: Event) => {
          draft.to = (ev.target as HTMLSelectElement).value;
          send.disabled = !ready();
        },
      }, el("option", { value: "", text: "Choose a team, a person or a job", disabled: true, selected: !draft.to }),
      holderOptions(job, draft.to.startsWith("job:") ? "" : draft.to, draft.to), jobOptions(job, draft.to)),
      "Nothing moves the job until it goes on. A job waited for lets it go on when it is done."),
      field("Why", el("input", {
        type: "text", value: draft.reason, maxlength: 500, "data-focus": "job-wait-reason", placeholder: "Needs a DNS record (optional for a job)",
        oninput: (ev: Event) => {
          draft.reason = (ev.target as HTMLInputElement).value;
          send.disabled = !ready();
        },
      }))),
    el("div", { class: "conn-actions" }, send,
      el("button", { type: "button", class: "btn", text: "Cancel", onclick: () => {
        draft.open = false;
        redraw();
      } })));
}

function subDraft(job: JobDetail): typeof data.drafts.sub {
  const draft = data.drafts.sub;
  if (draft.jobId !== job.id) Object.assign(draft, { jobId: job.id, open: false, title: "", text: "", to: "", pipe: "", priority: "", effort: "" });
  return draft;
}

/** A job takes sub jobs while it is open, is not one itself, waits for nothing else, and is not at a step that opens
 * its own. */
const takesSubJobs = (job: JobDetail): boolean => open(job) && !job.parent && job.step_type !== "jobs" && (!job.waiting_for || job.waiting_for === data.SUB_JOBS);

function subJobButton(job: JobDetail, redraw: () => void): HTMLElement | null {
  if (!takesSubJobs(job)) return null;
  const draft = subDraft(job);
  return el("button", { type: "button", class: "btn", "aria-expanded": String(draft.open), "data-focus": "job-sub", text: "Add sub job", onclick: () => {
    draft.open = !draft.open;
    redraw();
  } });
}

/** The form that opens a sub job for a team or a person. */
function subJobForm(job: JobDetail, redraw: () => void): HTMLElement | null {
  const draft = subDraft(job);
  if (!draft.open || !takesSubJobs(job)) return null;
  const listed = data.projects();
  const pipes = listed.state === "ready" ? data.choicesOf(listed.data).find((p) => p.name === job.project)?.pipes ?? [] : [];
  const sending = data.pendingOf(`sub:${job.id}`)?.state === "sending";
  const ready = (): boolean => !sending && draft.title.trim() !== "";
  const send = el("button", { type: "button", class: "btn primary", disabled: !ready(), "data-focus": "job-sub-send", text: "Open sub job", onclick: async () => {
    // Left open: a job that needs one team's answer often needs another's.
    if (await data.openSubJob(job.id, draft)) Object.assign(draft, { title: "", text: "", to: "", pipe: "", priority: "", effort: "" });
    redraw();
  } });
  return el("div", { class: "panel conn-form sub-job-form" },
    el("h3", { text: "Add sub job" }),
    el("p", { class: "sub", text: "This job waits until all its sub jobs are done. Who gets one also reads this job's request." }),
    el("div", { class: "conn-grid" },
      field("Title", el("input", {
        type: "text", value: draft.title, maxlength: 200, "data-focus": "job-sub-title", placeholder: "Security review",
        oninput: (ev: Event) => {
          draft.title = (ev.target as HTMLInputElement).value;
          send.disabled = !ready();
        },
      })),
      canHold(job) ? field("Assign to", el("select", {
        "data-focus": "job-sub-to",
        onchange: (ev: Event) => {
          draft.to = (ev.target as HTMLSelectElement).value;
        },
      }, el("option", { value: "", text: "Unassigned", selected: !draft.to }), holderOptions(job, draft.to, draft.to))) : null,
      field("Pipe", el("select", {
        "data-focus": "job-sub-pipe",
        onchange: (ev: Event) => {
          draft.pipe = (ev.target as HTMLSelectElement).value;
        },
      }, el("option", { value: "", text: "One answer (no agent)", selected: !draft.pipe }),
      pipes.map((name) => el("option", { value: name, text: name, selected: draft.pipe === name }))),
      "One answer: a person does it and answers DONE or REJECT."),
      field("Priority", el("select", {
        "data-focus": "job-sub-priority",
        onchange: (ev: Event) => {
          draft.priority = (ev.target as HTMLSelectElement).value as Priority | "";
        },
      }, el("option", { value: "", text: `As this job (${PRIORITY_NAME[job.priority]})`, selected: !draft.priority }),
      priorityOptions(draft.priority))),
      field("Effort", el("select", {
        "data-focus": "job-sub-effort",
        onchange: (ev: Event) => {
          draft.effort = (ev.target as HTMLSelectElement).value as Effort | "";
        },
      }, el("option", { value: "", text: `As this job (${EFFORT_NAME[job.effort]})`, selected: !draft.effort }),
      effortOptions(draft.effort)))),
    field("What is needed", el("textarea", {
      rows: 3, "data-focus": "job-sub-text",
      oninput: (ev: Event) => {
        draft.text = (ev.target as HTMLTextAreaElement).value;
      },
    }, draft.text)),
    el("div", { class: "conn-actions" }, send,
      el("button", { type: "button", class: "btn", text: "Close", onclick: () => {
        draft.open = false;
        redraw();
      } })));
}

function stopDraft(job: JobDetail): typeof data.drafts.stop {
  const draft = data.drafts.stop;
  if (draft.jobId !== job.id) Object.assign(draft, { jobId: job.id, open: false, reason: "" });
  return draft;
}

function stopButton(job: JobDetail, redraw: () => void): HTMLElement | null {
  if (!job.may_stop) return null;
  const draft = stopDraft(job);
  return el("button", { type: "button", class: "btn", "aria-expanded": String(draft.open), "data-focus": "job-stop", text: "Stop…", onclick: () => {
    draft.open = !draft.open;
    redraw();
  } });
}

/** The form that ends the job. A reason is asked for: the history keeps it, and the job's issue is told. */
function stopForm(job: JobDetail, redraw: () => void): HTMLElement | null {
  const draft = stopDraft(job);
  if (!draft.open || !job.may_stop) return null;
  const sending = data.pendingOf(`stop:${job.id}`)?.state === "sending";
  const ready = (): boolean => !sending && draft.reason.trim() !== "";
  const send = el("button", { type: "button", class: "btn danger", disabled: !ready(), "data-focus": "job-stop-send", text: "Stop job", onclick: async () => {
    if (await data.stop(job.id, draft.reason.trim())) Object.assign(draft, { open: false, reason: "" });
    redraw();
  } });
  const left = job.sub_jobs.some((s) => s.status === "running" || s.status === "waiting") ? " Its open sub jobs go on." : "";
  return el("div", { class: "panel conn-form" },
    el("h3", { text: "Stop job" }),
    el("p", { class: "sub", text: `The job ends as rejected and cannot be started again.${job.pr ? " Its pull request stays open." : ""}${left}` }),
    el("div", { class: "conn-grid" },
      field("Why", el("input", {
        type: "text", value: draft.reason, maxlength: 500, "data-focus": "job-stop-reason", placeholder: "Duplicate of MF-57",
        oninput: (ev: Event) => {
          draft.reason = (ev.target as HTMLInputElement).value;
          send.disabled = !ready();
        },
      }), job.issue ? "Also written on the job's issue." : "")),
    el("div", { class: "conn-actions" }, send,
      el("button", { type: "button", class: "btn", text: "Cancel", onclick: () => {
        draft.open = false;
        redraw();
      } })));
}

/** The job's sub jobs and how each stands. */
function subJobsPanel(job: JobDetail): HTMLElement | null {
  if (!job.sub_jobs.length) return null;
  return el("div", { class: "panel flush sub-jobs" },
    el("div", { class: "panel-title" }, el("h3", { text: "Sub jobs" }),
      el("span", { class: "dim", text: `${job.sub_jobs.filter((s) => s.status === "done").length} of ${job.sub_jobs.length} done` })),
    el("div", { class: "scroll" }, el("table", { class: "jobs" },
      el("thead", {}, el("tr", {}, ["Job", "Title", "Assigned to", "Status", "Finished"].map((t) => el("th", { scope: "col", text: t })))),
      el("tbody", {}, job.sub_jobs.map((s) => el("tr", {},
        el("td", { class: "mono nowrap", text: keyIn(job, s) }),
        el("td", {}, s.id === null ? s.title : el("a", { href: jobHref(s.id), "data-focus": `sub:${s.id}`, text: s.title })),
        el("td", { text: s.assignee_name || "Unassigned", class: s.assignee_name ? "" : "dim" }),
        el("td", { class: "nowrap" }, pill(STATUS[s.status])),
        el("td", { class: "dim nowrap", title: when(s.finished_at), text: s.finished_at ? ago(s.finished_at) : "" })))))));
}

/** What a sub job asks for, and under it the request its parent was made from, which who has only this job sees nowhere
 * else. */
function parentPanel(job: JobDetail): HTMLElement | null {
  if (!job.parent) return null;
  return el("div", { class: "panel sub-job-request" },
    job.text.trim() ? [el("h3", { text: "What is needed" }), mdPreview(job.text, { focus: "sub-job-request", extra: "sp-md" })] : null,
    el("details", { open: true },
      el("summary", {}, el("strong", { text: `Part of ${parentLabel(job)}: ${job.parent.title}` })),
      job.parent.text.trim() ? mdPreview(job.parent.text, { focus: "parent-request", extra: "sp-md" }) : el("p", { class: "dim", text: "No text." })));
}

/** What the job waits for and why, and the button that lets it go on. */
function blockedBanner(job: JobDetail): HTMLElement | null {
  if (!job.waiting_for) return null;
  const draft = waitDraft(job);
  const who = el("div", {}, el("strong", {}, "Waiting for ",
      job.waiting_job === null ? job.waiting_name : el("a", { href: jobHref(job.waiting_job), text: job.waiting_name })),
      ended(job), job.waiting_reason ? ` — ${job.waiting_reason}` : "",
      el("span", { class: "dim", title: when(job.waiting_since), text: ` · asked ${job.waiting_by_name ? `by ${job.waiting_by_name} ` : ""}${ago(job.waiting_since)}` }));
  if (job.waits_at_jobs_step) {
    return el("div", { class: "banner wait", role: "status" }, who,
      job.may_answer ? el("button", { type: "button", class: "btn", "data-focus": "job-end-step", text: "End step…", onclick: () => go(stepHref(job.id, job.step, { tab: "answer" })) }) : null);
  }
  return el("div", { class: "banner wait job-blocked", role: "status" }, who,
    el("input", {
      type: "text", class: "tbox-input", value: draft.note, "aria-label": "Note for the next steps", placeholder: "Note for the next steps (optional)",
      "data-focus": "job-continue-note",
      oninput: (ev: Event) => {
        draft.note = (ev.target as HTMLInputElement).value;
      },
    }),
    el("button", {
      type: "button", class: "btn primary", "data-focus": "job-continue", text: "Continue",
      disabled: data.pendingOf(`wait:${job.id}`)?.state === "sending",
      onclick: async () => {
        if (await data.resume(job.id, draft.note)) draft.note = "";
      },
    }));
}

function waitingBanner(job: JobDetail): HTMLElement | null {
  if (job.waiting_for || !byPerson(job) || !(job.status === "running" || job.status === "waiting") || !job.outcomes.length) return null;
  return el("div", { class: "banner wait", role: "status" },
    el("div", {}, el("strong", { text: `Waiting for ${whoText(job.who) || "a person"}` }), ` at ${job.step}.`,
      job.ask ? ` ${job.ask.trim()}` : null),
    el("button", { type: "button", class: "btn primary", "data-focus": "answer-open", text: "Answer", onclick: () => go(stepHref(job.id, job.step, { tab: "answer" })) }));
}

const seen = new Set<number>();

/** The page of one job. */
export function jobPage(slot: Slot<JobDetail>, id: number, panel: Panel | null, redraw: () => void): HTMLElement[] {
  const crumbs = el("nav", { class: "crumbs", "aria-label": "Breadcrumb" },
    el("a", { href: "#/jobs", text: "Jobs" }), el("span", { class: "dim", text: " / " }),
    el("span", { class: "mono", text: slot.state === "ready" ? jobLabel(slot.data) : jobKey(id) }));
  if (panel === null || slot.state !== "ready") noPanel();
  if (slot.state === "loading") return drawTraces(() => [crumbs, el("p", { class: "dim", text: "Loading…" })]);
  if (slot.state === "failed") {
    // A job this page has shown and no longer may was handed on: its team lost it, or the wait for them ended.
    const missing = seen.has(id) ? "This job is no longer with you." : `There is no job ${jobKey(id)}.`;
    return drawTraces(() => [crumbs, slot.status === 404 ? notice(missing) : el("p", { class: "error", text: `Could not load job ${id}: ${slot.message}` })]);
  }
  const job = slot.data;
  seen.add(job.id);
  return drawTraces(() => {
    const visits = visitsOf(job);
    const aside = panel === null ? null : panel.kind === "step" ? stepPanel(job, panel, visits, { redraw }) : jobPanel(job, { redraw });
    const main = el("div", { class: "job-main" },
      crumbs,
      el("div", { class: "head agent-head" },
        el("div", {}, el("div", { class: "pipe-title" }, el("h1", { text: job.title }), statusPill(job), priorityChip(job)), summaryLine(job, visits)),
        el("div", { class: "job-actions" },
          prioritySelect(job),
          effortSelect(job),
          assigneeSelect(job),
          waitButton(job, redraw),
          subJobButton(job, redraw),
          stopButton(job, redraw),
          filesSidebarOpen() ? null : el("button", { type: "button", class: "btn", "data-focus": "files-open", text: "Files", onclick: () => {
            setFilesSidebarOpen(true);
            redraw();
          } }),
          el("button", { type: "button", class: "btn", "aria-pressed": String(panel?.kind === "job"), "data-focus": "job-details", text: "Details",
            onclick: () => go(panel?.kind === "job" ? jobHref(job.id) : detailsHref(job.id), true) }))),
      failure(`assign:${job.id}`, "The job was not assigned"),
      failure(`priority:${job.id}`, "The priority was not changed"),
      failure(`effort:${job.id}`, "The effort was not changed"),
      failure(`wait:${job.id}`, "The job's wait was not changed"),
      failure(`sub:${job.id}`, "The sub job was not opened"),
      failure(`stop:${job.id}`, "The job was not stopped"),
      blockedBanner(job),
      waitForm(job, redraw),
      subJobForm(job, redraw),
      stopForm(job, redraw),
      job.note ? el("div", { class: "notice", role: "status" }, movesItself(job) ? null : el("strong", { text: job.status === "running" ? "Not moving: " : "Note: " }), movesItself(job) ? job.note[0].toUpperCase() + job.note.slice(1) : job.note) : null,
      job.issue_note ? el("div", { class: "notice", role: "status" }, el("strong", { text: "Ticket not moved: " }), job.issue_note) : null,
      waitingBanner(job),
      parentPanel(job),
      subJobsPanel(job),
      graphPanel(job, visits, panel),
      historyPanel(job, visits, panel));
    return [el("div", { class: `${aside ? layoutClass() : "job-layout"}${aside ? " has-panel" : ""}` }, main, aside)];
  });
}
