// Jobs: a table of every job, a form to make one, and a page per job with its pipe, where it is, the files its
// steps wrote, and a box to answer a person's step or report how another step ended.
//
// A job is one run of a pipe. A worker moves it through the steps that have a deployed agent; a person answers
// the human steps; a coding tool can report the rest (see the MCP tools). The page shows all of them alike.
//
// Routes: #/jobs, #/jobs/<id>.
import { dagLegend, dagView } from "../lib/dag";
import { diffView, isDiffFile } from "../lib/diff";
import { el } from "../lib/dom";
import { fileTree } from "../lib/file-tree";
import { ago, plural, when } from "../lib/format";
import { isMarkdown, mdMode, mdModeBar, mdPreview } from "../lib/markdown-view";
import * as data from "./job-data";
import type { Graph, HistoryEntry, Job, JobDetail, Listing, ProjectChoice, Slot, Status } from "./job-data";

export type JobsRoute = { kind: "list" } | { kind: "job"; id: number };
type Options = { query: string; filter: string; setFilter: (filter: string) => void; rerender: () => void };

/** Where in the Jobs pages a hash points. */
export function jobsRoute(hash: string): JobsRoute {
  const parts = hash.replace(/^#\/?/, "").split("/").filter((p) => p.length);
  const id = Number(parts[1]);
  return parts[0] === "jobs" && Number.isInteger(id) && id > 0 ? { kind: "job", id } : { kind: "list" };
}

export const jobHref = (id: number): string => `#/jobs/${id}`;

/** A job as people name it: its project and its number there, as `hello-world #3`. */
const jobLabel = (job: Job): string => `${job.project} #${job.number}`;

/** A link to the job's issue. The address comes from GitHub, but only a web address is made a link. */
function issueLink(job: Job): HTMLElement | null {
  const issue = job.issue;
  if (!issue || !/^https?:\/\//i.test(issue.url)) return null;
  return el("a", { class: "issue-link", href: issue.url, target: "_blank", rel: "noopener noreferrer", title: `Opened by @${issue.author}`, text: `issue #${issue.number}` });
}

/** A link to the job's pull request, as for the issue. */
function prLink(job: Job): HTMLElement | null {
  const pr = job.pr;
  if (!pr || !pr.url || !/^https?:\/\//i.test(pr.url)) return null;
  return el("a", { class: "issue-link", href: pr.url, target: "_blank", rel: "noopener noreferrer", title: job.branch ? `Branch ${job.branch}` : "", text: `PR #${pr.number}` });
}

/** The tokens a step's agent used, short (`12k`), with the split in the tooltip. */
function tokensCell(usage: HistoryEntry["usage"]): HTMLElement {
  if (!usage) return el("td", { class: "dim", text: "" });
  const total = usage.input_tokens + usage.output_tokens;
  const short = total >= 10000 ? `${Math.round(total / 1000)}k` : total >= 1000 ? `${(total / 1000).toFixed(1)}k` : String(total);
  return el("td", { class: "mono", title: `${usage.input_tokens.toLocaleString()} read, ${usage.output_tokens.toLocaleString()} written`, text: short });
}

// ---- small pieces ----
type Look = { cls: string; text: string; hint: string };
const STATUS: Record<Status, Look> = {
  running: { cls: "st-running", text: "Running", hint: "At a step a worker or a coding tool does." },
  waiting: { cls: "st-waiting", text: "Waiting for a person", hint: "At a step a person answers." },
  done: { cls: "st-success", text: "Done", hint: "The job reached done." },
  rejected: { cls: "st-failed", text: "Rejected", hint: "The job was turned down." },
  failed: { cls: "st-failed", text: "Failed", hint: "The job ended in failed." },
};

/** The status people see: a running job with a note is not moving, and the note says why, so it is blocked. */
export type Shown = Status | "blocked";
export function displayStatus(job: Job): Shown {
  return job.status === "running" && job.note ? "blocked" : job.status;
}

const BLOCKED: Look = { cls: "st-retry", text: "Blocked", hint: "Not moving: the note says why." };
const ORDER: Shown[] = ["running", "blocked", "waiting", "done", "failed", "rejected"];

/** What a job looks like in a pill. */
function look(job: Job): Look {
  const shown = displayStatus(job);
  return shown === "blocked" ? { ...BLOCKED, hint: job.note } : STATUS[shown];
}

/** Whether a job has an open pull request: one the build opened that the job has not finished with. */
function openPr(job: Job): boolean {
  return job.pr !== null && !["done", "rejected", "failed"].includes(job.status);
}

function statusPill(job: Job): HTMLElement {
  const l = look(job);
  return el("span", { class: `pill ${l.cls}`, title: l.hint }, el("i", { class: "dot" }), l.text);
}

function notice(...kids: (Node | string)[]): HTMLElement {
  return el("div", { class: "notice" }, ...kids);
}

function sentence(message: string): string {
  const text = message.trim();
  return text ? text[0].toUpperCase() + text.slice(1) + (/[.!?]$/.test(text) ? "" : ".") : text;
}

function failure(key: string, title: string): HTMLElement | null {
  const state = data.pendingOf(key);
  if (state?.state !== "failed") return null;
  return el("div", { class: "banner bad", role: "alert" },
    el("div", {}, el("strong", { text: title }), el("span", { text: `. ${sentence(state.message)}` }),
      el("button", { type: "button", class: "btn banner-close", text: "Dismiss", onclick: () => data.dismiss(key) })));
}

// ---- the table of jobs ----
function rowMatches(job: Job, query: string): boolean {
  const q = query.trim().toLowerCase();
  if (!q) return true;
  return [jobLabel(job), job.issue ? `issue #${job.issue.number}` : "", job.title, job.project, job.pipe, job.step, job.note, look(job).text].some((t) => t.toLowerCase().includes(q));
}

function field(label: string, control: HTMLElement, help = ""): HTMLElement {
  return el("label", { class: "conn-field" },
    el("span", { class: "conn-label", text: label }), control, help ? el("span", { class: "conn-help dim", text: help }) : null);
}

function newJobForm(choices: ProjectChoice[], options: Options): HTMLElement {
  const form = data.drafts.job;
  if (!choices.some((c) => c.name === form.project)) form.project = choices[0]?.name ?? "";
  const chosen = choices.find((c) => c.name === form.project);
  if (form.pipe && !chosen?.pipes.includes(form.pipe)) form.pipe = "";
  const sending = data.pendingOf("new")?.state === "sending";
  const canMake = (): boolean => !sending && form.project !== "" && form.title.trim() !== "" && !chosen?.problem;
  const create = async (): Promise<void> => {
    const id = await data.createJob(form.project, form.pipe, form.title.trim(), form.text);
    if (id === null) return;
    Object.assign(form, { open: false, pipe: "", title: "", text: "" });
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
  const { jobs, error } = slot.data;
  const count = (status: Shown): number => jobs.filter((j) => displayStatus(j) === status).length;
  const running = count("running");
  const blocked = count("blocked");
  const waiting = count("waiting");
  const pick = options.filter;
  const shown = jobs
    .filter((job) => pick === "all" || (pick === "prs" ? openPr(job) : displayStatus(job) === pick))
    .filter((job) => rowMatches(job, options.query));
  const open = (id: number): void => {
    location.hash = jobHref(id);
  };
  const body = shown.map((job) => el("tr", {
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
      " ", issueLink(job), " ", prLink(job),
      job.note ? el("div", { class: "dim job-note", text: job.note }) : null),
    el("td", { class: "mono", text: job.project }),
    el("td", { class: "mono", text: job.pipe }),
    el("td", { class: "mono", text: job.step }),
    el("td", {}, statusPill(job)),
    el("td", { class: "dim", title: when(job.created_at), text: ago(job.created_at) })));
  const table = shown.length
    ? el("div", { class: "scroll" }, el("table", { class: "jobs jobs-table" },
      el("thead", {}, el("tr", {}, ["Job", "Project", "Pipe", "Step", "Status", "Made"].map((t) => el("th", { scope: "col", text: t })))),
      el("tbody", {}, body)))
    : el("div", { class: "empty", text: jobs.length ? "No job matches." : "No jobs yet. Make one with New job." });
  const form_ = form.open ? projectsForm(options) : null;
  return [
    head(`${plural(jobs.length, "job")} · ${running} running${blocked ? ` · ${blocked} blocked` : ""} · ${waiting} waiting for a person`),
    error ? el("div", { class: "banner bad", "aria-label": "Jobs database" },
      el("div", {}, el("strong", { text: "Jobs are not available" }), el("span", { text: ". They are kept in the platform database." })),
      el("div", { class: "mono wrap dim", text: error })) : null,
    form_,
    jobs.length ? statusChips(jobs, options) : null,
    el("div", { class: "panel flush" }, table),
  ].filter((node) => node !== null);
}

/** One chip per status that has jobs, with its count, and Open PRs: the filter the Overview cards open the page with. */
function statusChips(jobs: Job[], options: Options): HTMLElement {
  const prs = jobs.filter(openPr).length;
  const chip = (id: string, label: string, n: number): HTMLElement => el("button", {
    type: "button", class: `fchip${id !== "all" && id !== "prs" ? ` ${id === "blocked" ? BLOCKED.cls : STATUS[id as Status].cls}` : ""}`, "aria-pressed": String(options.filter === id), "data-focus": `jobfilter:${id}`,
    onclick: () => options.setFilter(id),
  }, id !== "all" && id !== "prs" ? el("i", { class: "dot", "aria-hidden": "true" }) : null, label, el("b", { text: String(n) }));
  return el("div", { class: "fchips jobs-filter", role: "group", "aria-label": "Status" },
    chip("all", "All", jobs.length),
    ORDER.map((id) => ({ id, n: jobs.filter((j) => displayStatus(j) === id).length })).filter((c) => c.n || c.id === options.filter).map((c) => chip(c.id, c.id === "blocked" ? BLOCKED.text : STATUS[c.id as Status].text, c.n)),
    prs || options.filter === "prs" ? chip("prs", "Open PRs", prs) : null);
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

// ---- one job ----
const GRAPH_STATES = { success: "success", running: "running", waiting: "waiting", skipped: "skipped", failed: "failed", none: "none", disabled: "disabled" } as const;
type NodeState = { state: keyof typeof GRAPH_STATES; visits: string[]; seconds: number };

/** What the pipe's graph shows of the job: each step coloured by what happened in it, and each edge by how often. */
function graphOf(job: JobDetail): { states: Record<string, NodeState>; taken: Record<string, number> } {
  const graph: Graph = job.graph;
  const states: Record<string, NodeState> = {};
  const taken: Record<string, number> = {};
  for (const step of graph.steps) states[step.name] = { state: step.enabled ? "none" : "disabled", visits: [], seconds: 0 };
  for (const entry of job.history) {
    states[entry.step] ??= { state: "none", visits: [], seconds: 0 };
    states[entry.step].state = entry.skipped ? "skipped" : "success";
    states[entry.step].visits.push(entry.at);
    if (entry.outcome) taken[`${entry.step}.${entry.outcome}`] = (taken[`${entry.step}.${entry.outcome}`] ?? 0) + 1;
  }
  if (job.status === "running" || job.status === "waiting") {
    states[job.step] = { ...(states[job.step] ?? { visits: [], seconds: 0 }), state: job.status === "waiting" ? "waiting" : "running" };
  } else {
    states[job.step] = { state: job.status === "done" ? "success" : "failed", visits: [job.finished_at ?? job.created_at], seconds: 0 };
  }
  return { states, taken };
}

function pipePanel(job: JobDetail): HTMLElement {
  const { states, taken } = graphOf(job);
  return el("div", { class: "panel pipe-graph" },
    dagView(job.graph, { states, taken, zoomKey: `job:${job.id}`, label: `Pipe ${job.pipe} for job ${job.id}` }),
    dagLegend(true));
}

function whoText(who: JobDetail["who"]): string {
  return Array.isArray(who) ? who.join(", ") : who ?? "";
}

/** Who moved a job, as the history shows it. `github:ana` is what the scheduler records for a reply or a close on the issue. */
function byText(entry: HistoryEntry): string {
  const login = entry.by?.startsWith("github:") ? entry.by.slice("github:".length) : null;
  if (login === null) return entry.by ?? "";
  return entry.outcome === "ANSWER" ? `answered on GitHub by @${login}` : `@${login} on GitHub`;
}

function replyPanel(job: JobDetail): HTMLElement | null {
  if (!job.outcomes.length) return null;
  const reply = data.drafts.reply;
  if (reply.jobId !== job.id) Object.assign(reply, { jobId: job.id, text: "" });
  const key = `report:${job.id}`;
  const sending = data.pendingOf(key)?.state === "sending";
  const person = job.step_type === "human" || job.manual; // so is a step no worker runs: the pipe says manual, or its executor is not built
  const send = async (outcome: string): Promise<void> => {
    if (await data.report(job, outcome, reply.text, data.drafts.by.trim())) reply.text = "";
  };
  return el("div", { class: "panel job-reply" },
    el("h3", { text: person ? `Waiting for ${whoText(job.who) || "a person"}` : `Report how ${job.step} ended` }),
    person ? el("p", { class: "sub", text: job.ask ? sentence(job.ask)
      : job.manual ? `No worker runs the ${job.step} step, so a person does it. Do it, then answer here.`
        : `Answer the ${job.step} step.` }) : null,
    person && job.issue && whoText(job.who).split(", ").includes("author")
      ? el("p", { class: "sub" },
        `Replies come from the issue: the first reply by @${job.issue.author} after the question answers this step`,
        job.outcomes.includes("REJECT") ? ", and closing the issue rejects the job" : "", ". You can still answer here.")
      : null,
    person ? null : el("p", { class: "sub" }, "A worker runs this step when an agent named ", el("code", { text: job.step_type === "review" ? "reviewer" : job.step }),
      " is deployed. To do the step another way, report the outcome here: it moves the job on."),
    failure(key, "Not sent"),
    el("div", { class: "conn-grid" },
      field("Your name", el("input", {
        type: "text", value: data.drafts.by, maxlength: 80, "data-focus": "job-by", placeholder: "Recorded with the outcome",
        oninput: (ev: Event) => data.rememberBy((ev.target as HTMLInputElement).value),
      }))),
    field(`Text (saved as ${job.step}.md for the next steps)`, el("textarea", {
      rows: 4, "data-focus": "job-reply", placeholder: "Optional for most outcomes",
      oninput: (ev: Event) => {
        reply.text = (ev.target as HTMLTextAreaElement).value;
      },
    }, reply.text)),
    el("div", { class: "conn-actions outcomes" }, job.outcomes.map((outcome, at) => el("button", {
      type: "button", class: `btn${at === 0 ? " primary" : ""}${/REJECT|FAIL|BLOCK/.test(outcome) ? " danger" : ""}`,
      disabled: sending, "data-focus": `outcome:${outcome}`, onclick: () => void send(outcome), text: outcome,
    }))));
}

let shown: { jobId: number; name: string } | null = null;

const FILES_OPEN_KEY = "mfactory.files.open";

function readPref(key: string, fallback: boolean): boolean {
  try {
    const raw = localStorage.getItem(key);
    return raw === null ? fallback : JSON.parse(raw) !== false;
  } catch {
    return fallback;
  }
}

function writePref(key: string, value: boolean): void {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* storage can be missing */
  }
}

/** Whether the second sidebar of files is open. Shared with Pipelines. */
export function filesSidebarOpen(): boolean {
  return readPref(FILES_OPEN_KEY, true);
}

export function setFilesSidebarOpen(open: boolean): void {
  writePref(FILES_OPEN_KEY, open);
}

function currentFile(job: JobDetail): string {
  const names = job.files.map((f) => f.name);
  return shown?.jobId === job.id && names.includes(shown.name) ? shown.name
    : job.shows && names.includes(job.shows) ? job.shows : names[names.length - 1] ?? "";
}

function pickFile(jobId: number, name: string): void {
  shown = { jobId, name };
  data.refresh();
  redrawNow();
}

function fileBody(job: JobDetail, current: string): HTMLElement {
  const body = data.file(job.id, current);
  const modeKey = `job:${job.id}:${current}`;
  const md = isMarkdown(current);
  const preview = md && mdMode(modeKey) === "preview";
  if (body.state === "loading") return el("p", { class: "dim", text: "Loading…" });
  if (body.state === "failed") return el("p", { class: "error", text: `Could not load ${current}: ${body.message}` });
  const diff = isDiffFile(current, body.data);
  if (preview && diff) {
    return el("div", { class: "fileview md-pane file-pane" },
      el("div", { class: "md-bar" }, mdModeBar(modeKey, redrawNow)),
      diffView(body.data, { focus: "job-file" }));
  }
  if (preview) {
    return el("div", { class: "fileview md-pane file-pane" },
      el("div", { class: "md-bar" }, mdModeBar(modeKey, redrawNow)),
      mdPreview(body.data, { focus: "job-file", headerStrip: true }));
  }
  if (md) {
    return el("div", { class: "fileview md-pane file-pane" },
      el("div", { class: "md-bar" }, mdModeBar(modeKey, redrawNow)),
      el("pre", { class: "file md-source", tabindex: 0, "data-focus": "job-file", text: body.data }));
  }
  return el("div", { class: "fileview file-pane" },
    el("pre", { class: "file", tabindex: 0, "data-focus": "job-file", text: body.data }));
}

function filesPanel(job: JobDetail): HTMLElement {
  if (!job.files.length) {
    return el("div", { class: "panel" }, el("h3", { text: "Files" }), el("p", { class: "dim", text: "No step has written a file yet." }));
  }
  const current = currentFile(job);
  const file = job.files.find((f) => f.name === current);
  return el("div", { class: "panel" },
    el("div", { class: "head" },
      el("div", {}, el("h3", { text: current || "Files" }),
        file ? el("p", { class: "sub", text: `Written by ${file.step}, ${ago(file.at)}` }) : null),
      filesSidebarOpen() ? null : el("button", {
        type: "button", class: "btn", "data-focus": "files-open", text: "Show files",
        onclick: () => {
          setFilesSidebarOpen(true);
          redrawNow();
        },
      })),
    fileBody(job, current));
}

/** The second sidebar: the job's files as a tree from the root, with a close button. */
export function jobFilesSidebar(jobId: number, close: () => void): HTMLElement[] {
  const slot = data.detail(jobId);
  const head = el("div", { class: "side2-head" },
    el("span", { class: "side2-title", text: "Files" }),
    el("button", {
      type: "button", class: "side2-close", "aria-label": "Close files", title: "Close files", "data-focus": "files-close", onclick: close,
    }, el("span", { "aria-hidden": "true", text: "×" })));
  if (slot.state === "loading") return [head, el("p", { class: "dim ftree-note", text: "Loading…" })];
  if (slot.state === "failed") return [head, el("p", { class: "error ftree-note", text: slot.message })];
  const job = slot.data;
  if (!job.files.length) return [head, el("p", { class: "dim ftree-note", text: "No step has written a file yet." })];
  const current = currentFile(job);
  return [
    head,
    fileTree(job.files.map((file) => ({
      path: file.name,
      current: file.name === current,
      title: `Written by ${file.step}, ${ago(file.at)}`,
      focus: `jobfile:${file.name}`,
      onclick: () => pickFile(job.id, file.name),
    })), `job:${job.id}`),
  ];
}

function requestPanel(job: JobDetail): HTMLElement {
  if (!job.text.trim()) return el("div", { class: "panel" }, el("h3", { text: "Request" }), el("p", { class: "dim", text: "No text." }));
  const modeKey = `job:${job.id}:request`;
  const preview = mdMode(modeKey) === "preview";
  return el("div", { class: "panel prompt-panel" },
    el("div", { class: "head" }, el("h3", { text: "Request" }), mdModeBar(modeKey, redrawNow)),
    preview ? mdPreview(job.text, { focus: "job-request" }) : el("pre", { class: "prompt md-source", tabindex: 0, "data-focus": "job-request", text: job.text }));
}

function historyPanel(job: JobDetail): HTMLElement {
  const rows: HistoryEntry[] = [...job.history].reverse();
  return el("div", { class: "panel flush" },
    el("div", { class: "panel-title" }, el("h3", { text: "History" }), el("span", { class: "dim", text: plural(job.history.length, "move") })),
    rows.length
      ? el("div", { class: "scroll" }, el("table", { class: "jobs" },
        el("thead", {}, el("tr", {}, ["When", "Step", "Outcome", "Went to", "By", "Tokens", "Why"].map((t) => el("th", { scope: "col", text: t })))),
        el("tbody", {}, rows.map((h) => el("tr", { class: h.skipped ? "dim" : "" },
          el("td", { class: "dim", title: when(h.at), text: ago(h.at) }),
          el("td", { class: "mono", text: h.step }),
          el("td", { class: "mono", text: h.outcome ?? "escalated" }),
          el("td", { class: "mono", text: h.to }),
          el("td", { text: byText(h) }),
          tokensCell(h.usage),
          el("td", { class: "wrap", text: h.skipped ? "switched off" : h.reason }))))))
      : el("p", { class: "dim job-empty", text: "The job has not left its first step." }));
}

function jobView(slot: Slot<JobDetail>, id: number): HTMLElement[] {
  const crumbs = el("nav", { class: "crumbs", "aria-label": "Breadcrumb" },
    el("a", { href: "#/jobs", text: "Jobs" }), el("span", { class: "dim", text: " / " }),
    el("span", { class: "mono", text: slot.state === "ready" ? jobLabel(slot.data) : `#${id}` }));
  if (slot.state === "loading") return [crumbs, el("p", { class: "dim", text: "Loading…" })];
  if (slot.state === "failed") {
    return [crumbs, slot.status === 404 ? notice(`There is no job ${id}.`) : el("p", { class: "error", text: `Could not load job ${id}: ${slot.message}` })];
  }
  const job = slot.data;
  const issue = issueLink(job);
  const pull = prLink(job);
  return [
    crumbs,
    el("div", { class: "head agent-head" },
      el("div", {}, el("div", { class: "pipe-title" }, el("h1", { text: job.title }), statusPill(job)),
        el("p", { class: "sub" },
          el("span", { class: "mono", text: jobLabel(job) }), " · pipe ", el("span", { class: "mono", text: job.pipe }),
          " · at ", el("span", { class: "mono", text: job.step }), ` · made ${ago(job.created_at)}`,
          issue ? [" · from ", issue] : null, pull ? [" · ", pull] : null))),
    job.note ? el("div", { class: "notice", role: "status" }, el("strong", { text: job.status === "running" ? "Not moving: " : "Note: " }), job.note) : null,
    el("div", { class: "agent-body" }, pipePanel(job), replyPanel(job), filesPanel(job), requestPanel(job), historyPanel(job)),
  ].filter((node) => node !== null);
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
  return route.kind === "job" ? jobView(data.detail(route.id), route.id) : listView(data.listing(), options);
}

/** The jobs of every project, for the Overview: the same list the Jobs page shows, kept fresh the same way. */
export function overviewJobs(rerender: () => void): Job[] {
  data.beginDraw(rerender);
  const found = data.listing();
  return found.state === "ready" ? found.data.jobs : [];
}
