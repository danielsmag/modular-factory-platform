// The box that answers a person's step, or reports how another step ended. It lives on a step's Answer tab.
import { el } from "../lib/dom";
import { byPerson, failure, field, issueAuthor, sentence, whoText } from "./job-common";
import * as data from "./job-data";
import type { JobDetail } from "./job-data";

/** Who, besides the organization's admin, the step's `who` lets answer here. */
function answeredBy(job: JobDetail): string {
  const roles = whoText(job.who).split(", ").filter(Boolean);
  const names: string[] = [];
  if (roles.includes("author")) names.push("the issue's author");
  if (!roles.length || roles.some((role) => role !== "author" && role !== "operator"))
    names.push(job.team ? `the team ${job.team}` : "anyone who sees the project");
  return names.join(", ") || "nobody else";
}

export function replyPanel(job: JobDetail): HTMLElement | null {
  if (!job.outcomes.length) return null;
  if (job.waiting_for && !job.waits_at_jobs_step) {
    return el("div", { class: "job-reply" },
      el("h3", { text: `Waiting for ${job.waiting_name}` }),
      el("p", { class: "sub", text: `It takes no answer until it goes on. ${sentence(job.waiting_reason)}` }));
  }
  const reply = data.drafts.reply;
  if (reply.jobId !== job.id) Object.assign(reply, { jobId: job.id, text: "" });
  const key = `report:${job.id}`;
  const sending = data.pendingOf(key)?.state === "sending";
  const person = byPerson(job); // so is a step no worker runs: the pipe says manual, or its executor is not built
  const jira = job.issue?.source === "jira";
  if (!job.may_answer) {
    return el("div", { class: "job-reply" },
      el("h3", { text: person ? `Waiting for ${whoText(job.who) || "a person"}` : `The ${job.step} step is running` }),
      job.waits_at_jobs_step ? el("p", { class: "sub", text: `It waits for ${job.waiting_name}, and ends by itself.` }) : null,
      person && job.ask ? el("p", { class: "sub", text: sentence(job.ask) }) : null,
      el("p", { class: "sub", text: `You may not answer it. It is for ${answeredBy(job)} and the organization's admin.` }));
  }
  const send = async (outcome: string): Promise<void> => {
    if (await data.report(job, outcome, reply.text)) reply.text = "";
  };
  return el("div", { class: "job-reply" },
    el("h3", { text: person ? `Waiting for ${whoText(job.who) || "a person"}` : `Report how ${job.step} ended` }),
    person ? el("p", { class: "sub", text: job.ask ? sentence(job.ask)
      : job.manual ? `No worker runs the ${job.step} step, so a person does it. Do it, then answer here.`
        : `Answer the ${job.step} step.` }) : null,
    person && job.issue && whoText(job.who).split(", ").includes("author")
      ? el("p", { class: "sub" },
        `Replies come from the ${jira ? "ticket" : "issue"}: the first reply by ${issueAuthor(job.issue) || "its reporter"} after the question answers this step`,
        !job.outcomes.includes("REJECT") ? "" : jira ? ", and moving the ticket to a done status rejects the job" : ", and closing the issue rejects the job",
        ". You can still answer here.")
      : person && job.issue && whoText(job.who).split(", ").includes("maintainer")
        ? el("p", { class: "sub" },
          `Or answer on the ${jira ? "ticket" : "issue"}: a reply that starts with `, el("code", { text: "/mfactory" }),
          ` and says what you want in your own words, from ${job.team ? `a member of the team ${job.team}` : "someone who may answer it"}, moves the job.`)
        : null,
    job.step_type === "jobs" ? el("p", { class: "sub", text: job.waits_at_jobs_step
      ? `It waits for ${job.waiting_name}, and ends by itself: PASS when all are done, FAIL when one was not. You can end it now instead. Its open sub jobs then carry on.`
      : "A worker opens this step's sub jobs, and the step ends with them. You can end it here instead." })
      : person ? null : el("p", { class: "sub" }, "A worker runs this step when an agent named ", el("code", { text: job.step_type === "review" ? "reviewer" : job.step }),
      " is deployed. To do the step another way, report the outcome here: it moves the job on."),
    failure(key, "Not sent"),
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
