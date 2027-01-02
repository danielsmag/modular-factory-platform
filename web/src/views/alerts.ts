// What needs the reader, on top of the home page: one line for each thing that stays as it is until a person does
// something, with what they can do about it. Nothing shows when there is nothing to do.
//
// The jobs come from GET /api/v1/alerts, which says what each needs of this reader. Beside them stand the planner's open
// findings (planner.ts), the budgets that run out (budgets.ts), the answers to scheduled questions that are not read yet,
// and the problems of the projects.
//
// The reader can dismiss a line. That changes nothing but this list, and only in this browser. The line comes back when
// what it says changes, such as a budget that was running out and is now reached.
import { el } from "../lib/dom";
import { plural } from "../lib/format";
import { jobLabel, priorityChip, stopped, urgency } from "./job-common";
import { budgetAlerts } from "./budgets";
import * as data from "./job-data";
import type { JobAlert } from "./job-data";
import { jobHref } from "./job-route";
import { findingAlerts, scheduledAlerts } from "./planner";

/** One line. `tag` is a word or two that say what kind of thing it is. `key` names what it says, as `<kind>:<the rest>`:
 * with one, the reader can dismiss the line until the key changes. */
export type Alert = { tag: string; bad?: boolean; text: (Node | string)[]; actions: HTMLElement | null; key?: string };

/** The most lines shown until the reader asks for all. */
const SHOWN = 4;
let all = false;

const DISMISSED_KEY = "mfactory.alerts.dismissed";
/** The most dismissed lines kept, the newest ones. */
const KEPT = 200;
/** Whose dismissed lines `dismissed` holds: two people can sign in to one browser. */
let reader: string | null = null;
let dismissed: string[] = [];

const storeKey = (): string => `${DISMISSED_KEY}.${reader ?? ""}`;

function load(username: string): void {
  if (reader === username) return;
  reader = username;
  dismissed = [];
  try {
    const kept: unknown = JSON.parse(localStorage.getItem(storeKey()) ?? "[]");
    if (Array.isArray(kept)) dismissed = kept.filter((key): key is string => typeof key === "string");
  } catch {
    // nothing is dismissed then
  }
}

function keep(keys: string[]): void {
  dismissed = keys.slice(-KEPT);
  try {
    localStorage.setItem(storeKey(), JSON.stringify(dismissed));
  } catch {
    // they then stay away only as long as the page
  }
}

/** Forget the dismissed lines of a kind that are over, so that the same thing shows when it happens again. */
function forget(kind: string, alerts: Alert[]): void {
  const now = new Set(alerts.map((alert) => alert.key));
  const left = dismissed.filter((key) => !key.startsWith(`${kind}:`) || now.has(key));
  if (left.length < dismissed.length) keep(left);
}

const ACTION: Record<JobAlert["need"], string> = { wait: "Open", answer: "Answer", stuck: "Open" };

function tagOf(job: JobAlert): string {
  if (job.need === "answer") return "Needs an answer";
  if (job.need === "stuck") return "Stuck";
  return job.waiting_for.startsWith("team:") ? `Waits for ${job.waiting_name}` : "Waits for you";
}

function reason(job: JobAlert): string {
  if (job.need === "answer") return `at ${job.step}`;
  return job.need === "stuck" ? stopped(job) : job.waiting_reason;
}

function jobAlert(job: JobAlert): Alert {
  const badge = priorityChip(job);
  return {
    key: `job:${job.id}:${job.need}:${job.step}:${job.waiting_for}:${reason(job)}`,
    tag: tagOf(job),
    bad: job.need === "stuck",
    text: [
      el("a", { class: "plink", href: jobHref(job.id), text: jobLabel(job) }), ` ${job.title} `, ...(badge ? [badge, " "] : []),
      el("span", { class: "dim", text: [job.project, reason(job)].filter(Boolean).join(" · ") }),
    ],
    actions: el("a", { class: "btn", href: jobHref(job.id), "aria-label": `${ACTION[job.need]} ${jobLabel(job)}`, text: ACTION[job.need] }),
  };
}

const drops = (): HTMLElement[] => [...document.querySelectorAll<HTMLElement>(".alert-drop")];

function line(alert: Alert, rerender: () => void): HTMLElement {
  const { key } = alert;
  return el("li", { class: "alert-line" },
    el("span", { class: `chip ${alert.bad ? "bad" : "wait"}`, text: alert.tag }),
    el("div", { class: "alert-text" }, alert.text),
    alert.actions,
    key === undefined ? null : el("button", {
      type: "button", class: "alert-drop", "data-focus": `alert:${key}`, "aria-label": `Dismiss: ${alert.tag}`, title: "Dismiss until it changes", text: "✕",
      onclick: (ev: Event) => {
        const at = drops().indexOf(ev.currentTarget as HTMLElement);
        keep([...dismissed, key]);
        rerender();
        // The button is gone: the keyboard goes on from the line that took its place, or from what brings it back.
        (drops()[at] ?? drops().at(-1) ?? document.querySelector<HTMLElement>('[data-focus="alerts-back"]'))?.focus();
      },
    }));
}

/** `problems` are what is wrong with the projects in view, `username` is "" with sign-in off. Null when nothing needs
 * the reader, and nothing they dismissed still does. */
export function alertLines(problems: HTMLElement[], username: string, rerender: () => void): HTMLElement | null {
  load(username);
  const slot = data.alerts();
  const jobs = slot.state === "ready" ? slot.data.jobs : [];
  // Only some lines show at first, so an urgent or high job comes before the rest, whatever it needs.
  const raised = (job: JobAlert): boolean => urgency(job) < data.PRIORITIES.indexOf("normal");
  const of = (need: JobAlert["need"]): Alert[] => jobs.filter((job) => job.need === need && !raised(job)).map(jobAlert);
  const budgets = budgetAlerts();
  if (slot.state === "ready" && !slot.data.error) forget("job", jobs.map(jobAlert));
  if (data.budgetWarnings().state === "ready") forget("budget", budgets);
  const found: Alert[] = [
    ...(slot.state === "failed" ? [{ tag: "Alerts", bad: true, text: [`Could not load the jobs that need you: ${slot.message}`], actions: null }] : []),
    ...problems.map((problem) => ({ key: `project:${problem.textContent}`, tag: "Project", bad: true, text: [problem], actions: el("a", { class: "btn", href: "#/projects", text: "See projects" }) })),
    ...budgets, ...jobs.filter(raised).map(jobAlert), ...of("wait"), ...scheduledAlerts(), ...findingAlerts(), ...of("stuck"), ...of("answer"),
  ];
  const away = new Set(dismissed);
  const alerts = found.filter((alert) => alert.key === undefined || !away.has(alert.key));
  const hidden = found.length - alerts.length;
  const back = hidden
    ? el("button", {
      type: "button", class: "btn", "data-focus": "alerts-back", text: `Bring back ${hidden} dismissed`,
      onclick: () => {
        const shown = new Set(found.map((alert) => alert.key));
        keep(dismissed.filter((key) => !shown.has(key)));
        rerender();
      },
    })
    : null;
  if (!alerts.length) return back && el("div", { class: "alerts-none" }, back);
  const toggle = alerts.length > SHOWN
    ? el("button", {
      type: "button", class: "btn", "data-focus": "alerts-all", "aria-expanded": String(all), text: all ? "Show fewer" : `Show all ${alerts.length}`,
      onclick: () => {
        all = !all;
        rerender();
      },
    })
    : null;
  return el("section", { class: "alerts", "aria-label": "Alerts" },
    el("div", { class: "alerts-head" }, el("strong", { text: `${plural(alerts.length, "thing")} ${alerts.length === 1 ? "needs" : "need"} you` }),
      el("div", { class: "pf-actions" }, back, toggle)),
    el("ul", {}, (all ? alerts : alerts.slice(0, SHOWN)).map((alert) => line(alert, rerender))));
}
