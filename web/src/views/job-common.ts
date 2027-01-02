// What the Jobs pages share: how a job's status looks, the links to its issue and pull request, and the small parts of
// a form.
import { el } from "../lib/dom";
import type { Effort, HistoryEntry, IssueRef, Job, JobDetail, Priority, Status } from "./job-data";
import * as data from "./job-data";

/** A job as people name it: its key, as `MF-57`, unique across the platform. */
export const jobLabel = (job: Job): string => job.key;

/** The job's issue as its tracker writes it: `#12` on GitHub, `ABC-12` in Jira. */
export const issueName = (issue: IssueRef): string => issue.source === "jira" ? issue.key : `#${issue.key}`;

/** Who opened it: `@ana` on GitHub, `Ana Levi` in Jira. Empty when Jira does not say. */
export const issueAuthor = (issue: IssueRef): string => issue.source === "jira" ? issue.author_name : `@${issue.author}`;

/** What the lists call it, and what their search finds. */
export const issueText = (issue: IssueRef | null): string => !issue ? "" : issue.source === "jira" ? issue.key : `issue ${issueName(issue)}`;

/** A link to the job's issue. The address comes from its tracker, but only a web address is made a link. */
export function issueLink(job: Job): HTMLElement | null {
  const issue = job.issue;
  if (!issue || !/^https?:\/\//i.test(issue.url)) return null;
  return el("a", { class: "issue-link", href: issue.url, target: "_blank", rel: "noopener noreferrer", title: issueAuthor(issue) ? `Opened by ${issueAuthor(issue)}` : "", text: issueText(issue) });
}

/** A link to the job's pull request, as for the issue. */
export function prLink(job: Job): HTMLElement | null {
  const pr = job.pr;
  if (!pr || !pr.url || !/^https?:\/\//i.test(pr.url)) return null;
  return el("a", { class: "issue-link", href: pr.url, target: "_blank", rel: "noopener noreferrer", title: job.branch ? `Branch ${job.branch}` : "", text: `PR #${pr.number}` });
}

// ---- how urgent a job is ----
export const PRIORITY_NAME: Record<Priority, string> = { urgent: "Urgent", high: "High", normal: "Normal", low: "Low" };
/** 0 for the most urgent. */
export const urgency = (job: Job): number => data.PRIORITIES.indexOf(job.priority);

/** The badge of a job that is not normal: most are, and a badge on each would say nothing. */
export function priorityChip(job: Job): HTMLElement | null {
  if (job.priority === "normal") return null;
  const tone = { urgent: " bad", high: " warn", low: "" }[job.priority];
  return el("span", { class: `chip${tone}`, title: "Priority", text: PRIORITY_NAME[job.priority] });
}

/** The levels as the options of a dropdown. */
export const priorityOptions = (chosen: Priority | "", prefix = ""): HTMLElement[] =>
  data.PRIORITIES.map((value) => el("option", { value, text: `${prefix}${PRIORITY_NAME[value]}`, selected: value === chosen }));

// ---- how hard its agents think ----
export const EFFORT_NAME: Record<Effort, string> = { default: "Model's default", low: "Low", medium: "Medium", high: "High" };
export const EFFORT_HELP = "How hard its agents think. Lower mostly costs less, and may do worse on hard work.";
export const effortOptions = (chosen: Effort | "", prefix = ""): HTMLElement[] =>
  data.EFFORTS.map((value) => el("option", { value, text: `${prefix}${EFFORT_NAME[value]}`, selected: value === chosen }));

// ---- how a status looks ----
export type Look = { cls: string; text: string; hint: string };
export const STATUS: Record<Status, Look> = {
  running: { cls: "st-running", text: "Running", hint: "At a step a worker or a coding tool does." },
  waiting: { cls: "st-waiting", text: "Waiting for a person", hint: "At a step a person answers." },
  done: { cls: "st-success", text: "Done", hint: "The job reached done." },
  rejected: { cls: "st-failed", text: "Rejected", hint: "The job was turned down." },
  failed: { cls: "st-failed", text: "Failed", hint: "The job ended in failed." },
};

/** The status people see. A job that waits for someone is blocked, and so is a running job with a note: it is not
 * moving, and the note says why. One that `movesItself` has a note too, and is running. */
export type Shown = Status | "blocked";
export function displayStatus(job: Job): Shown {
  return job.waiting_for || (job.status === "running" && job.note && !movesItself(job)) ? "blocked" : job.status;
}

/** Something outside the platform works on the step, an agent or the repository's CI, and the note says how it goes. */
export const movesItself = (job: Job): boolean => job.with_remote || job.waiting_for_ci;

/** Why a job is not moving, "" when it is. */
export function stopped(job: Job): string {
  if (!job.waiting_for) return job.note;
  return `Waiting for ${job.waiting_name}${ended(job)}${job.waiting_reason ? `: ${job.waiting_reason}` : ""}`;
}

/** Said of a job waited for that will not get to done, so someone has to let the waiting one go on. */
export const ended = (job: Job): string =>
  job.waiting_status === "failed" ? ", which failed" : job.waiting_status === "rejected" ? ", which was rejected" : "";

export const BLOCKED: Look = { cls: "st-retry", text: "Blocked", hint: "Not moving: it says why." };

/** What a job looks like in a pill. */
export function look(job: Job): Look {
  const shown = displayStatus(job);
  return shown === "blocked" ? { ...BLOCKED, hint: stopped(job) } : STATUS[shown];
}

export const statusPill = (job: Job): HTMLElement => pill(look(job));

export function pill(l: Look): HTMLElement {
  return el("span", { class: `pill ${l.cls}`, title: l.hint }, el("i", { class: "dot" }), l.text);
}

export function notice(...kids: (Node | string)[]): HTMLElement {
  return el("div", { class: "notice" }, ...kids);
}

export function sentence(message: string): string {
  const text = message.trim();
  return text ? text[0].toUpperCase() + text.slice(1) + (/[.!?]$/.test(text) ? "" : ".") : text;
}

/** The banner for a write that failed, with a button to dismiss it. */
export function failure(key: string, title: string): HTMLElement | null {
  const state = data.pendingOf(key);
  if (state?.state !== "failed") return null;
  return el("div", { class: "banner bad", role: "alert" },
    el("div", {}, el("strong", { text: title }), el("span", { text: `. ${sentence(state.message)}` }),
      el("button", { type: "button", class: "btn banner-close", text: "Dismiss", onclick: () => data.dismiss(key) })));
}

export function field(label: string, control: HTMLElement, help = ""): HTMLElement {
  return el("label", { class: "conn-field" },
    el("span", { class: "conn-label", text: label }), control, help ? el("span", { class: "conn-help dim", text: help }) : null);
}

export function whoText(who: JobDetail["who"]): string {
  return Array.isArray(who) ? who.join(", ") : who ?? "";
}

/** Who moved a job, as the history shows it. `github:ana`, or `jira:<account id>` with a name, is what the
 * scheduler records for a reply or a close on the issue. */
export function byText(entry: HistoryEntry): string {
  const user = /^user:(.+)$/.exec(entry.by ?? "")?.[1];
  if (user) return entry.by_name || user;
  const token = /^mcp:(.+)$/.exec(entry.by ?? "")?.[1];
  if (token) return `${entry.by_name || token} over MCP`;
  const [, tracker, id] = /^(github|jira):(.+)$/.exec(entry.by ?? "") ?? [];
  if (!tracker) return entry.by ?? "";
  const [who, where] = tracker === "jira" ? [entry.by_name || id, "Jira"] : [`@${id}`, "GitHub"];
  return entry.outcome === "ANSWER" ? `answered on ${where} by ${who}` : `${who} on ${where}`;
}

/** Who an approval, a rejection or a stop came from: their name, else what their tracker calls them. */
export function deciderName(by: string, byName: string): string {
  const [, kind, id] = /^(user|github|jira):(.+)$/.exec(by) ?? [];
  return byName || (kind === "github" ? `@${id}` : id ?? by);
}

const DECIDED: Record<string, { text: string; cls: string }> = {
  APPROVE: { text: "Approved", cls: "good-text" },
  REJECT: { text: "Rejected", cls: "bad-text" },
  STOP: { text: "Stopped", cls: "bad-text" },
};

/** "Approved by Dana", colored by which it was. Null for any other outcome, or when no person gave it. */
export function decisionLine(outcome: string | null, by: string | null, byName: string): HTMLElement | null {
  const word = DECIDED[outcome ?? ""];
  if (!word || !by || !/^(user|github|jira):/.test(by)) return null;
  return el("span", { class: "decided" }, el("span", { class: word.cls, text: word.text }), ` by ${deciderName(by, byName)}`);
}

/** The tokens a step's agent used, short (`12k`). */
export function tokenTotal(usage: { input_tokens: number; output_tokens: number } | null | undefined): number {
  return usage ? usage.input_tokens + usage.output_tokens : 0;
}

/** The step a person does: a human step, or one no worker runs. */
export function byPerson(job: JobDetail): boolean {
  return job.step_type === "human" || job.manual;
}
