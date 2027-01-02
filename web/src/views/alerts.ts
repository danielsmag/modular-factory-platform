// What needs the reader, on top of the home page: one line for each thing that stays as it is until a person does
// something, with what they can do about it. Nothing shows when there is nothing to do.
//
// The jobs come from GET /api/v1/alerts, which says what each needs of this reader. Beside them stand the planner's open
// findings (planner.ts), the budgets that run out (budgets.ts), the answers to scheduled questions that are not read yet,
// and the problems of the projects.
import { el } from "../lib/dom";
import { plural } from "../lib/format";
import { jobLabel, priorityChip, stopped, urgency } from "./job-common";
import { budgetAlerts } from "./budgets";
import * as data from "./job-data";
import type { JobAlert } from "./job-data";
import { jobHref } from "./job-route";
import { findingAlerts, scheduledAlerts } from "./planner";

/** One line. `tag` is a word or two that say what kind of thing it is. */
export type Alert = { tag: string; bad?: boolean; text: (Node | string)[]; actions: HTMLElement | null };

/** The most lines shown until the reader asks for all. */
const SHOWN = 4;
let all = false;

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
    tag: tagOf(job),
    bad: job.need === "stuck",
    text: [
      el("a", { class: "plink", href: jobHref(job.id), text: jobLabel(job) }), ` ${job.title} `, ...(badge ? [badge, " "] : []),
      el("span", { class: "dim", text: [job.project, reason(job)].filter(Boolean).join(" · ") }),
    ],
    actions: el("a", { class: "btn", href: jobHref(job.id), "aria-label": `${ACTION[job.need]} ${jobLabel(job)}`, text: ACTION[job.need] }),
  };
}

function line(alert: Alert): HTMLElement {
  return el("li", { class: "alert-line" },
    el("span", { class: `chip ${alert.bad ? "bad" : "wait"}`, text: alert.tag }),
    el("div", { class: "alert-text" }, alert.text),
    alert.actions);
}

/** `problems` are what is wrong with the projects in view. Null when nothing needs the reader. */
export function alertLines(problems: HTMLElement[], rerender: () => void): HTMLElement | null {
  const slot = data.alerts();
  const jobs = slot.state === "ready" ? slot.data.jobs : [];
  // Only some lines show at first, so an urgent or high job comes before the rest, whatever it needs.
  const raised = (job: JobAlert): boolean => urgency(job) < data.PRIORITIES.indexOf("normal");
  const of = (need: JobAlert["need"]): Alert[] => jobs.filter((job) => job.need === need && !raised(job)).map(jobAlert);
  const alerts: Alert[] = [
    ...(slot.state === "failed" ? [{ tag: "Alerts", bad: true, text: [`Could not load the jobs that need you: ${slot.message}`], actions: null }] : []),
    ...problems.map((problem) => ({ tag: "Project", bad: true, text: [problem], actions: el("a", { class: "btn", href: "#/projects", text: "See projects" }) })),
    ...budgetAlerts(), ...jobs.filter(raised).map(jobAlert), ...of("wait"), ...scheduledAlerts(), ...findingAlerts(), ...of("stuck"), ...of("answer"),
  ];
  if (!alerts.length) return null;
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
    el("div", { class: "alerts-head" }, el("strong", { text: `${plural(alerts.length, "thing")} ${alerts.length === 1 ? "needs" : "need"} you` }), toggle),
    el("ul", {}, (all ? alerts : alerts.slice(0, SHOWN)).map(line)));
}
