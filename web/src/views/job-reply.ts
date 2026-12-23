// The box that answers a person's step, or reports how another step ended. It lives on a step's Answer tab.
import { el } from "../lib/dom";
import { byPerson, failure, field, issueAuthor, sentence, whoText } from "./job-common";
import * as data from "./job-data";
import type { JobDetail } from "./job-data";

export function replyPanel(job: JobDetail): HTMLElement | null {
  if (!job.outcomes.length) return null;
  const reply = data.drafts.reply;
  if (reply.jobId !== job.id) Object.assign(reply, { jobId: job.id, text: "" });
  const key = `report:${job.id}`;
  const sending = data.pendingOf(key)?.state === "sending";
  const person = byPerson(job); // so is a step no worker runs: the pipe says manual, or its executor is not built
  const jira = job.issue?.source === "jira";
  const send = async (outcome: string): Promise<void> => {
    if (await data.report(job, outcome, reply.text, data.drafts.by.trim())) reply.text = "";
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
          ` and says what you want in your own words, by ${jira ? "anyone who can comment on it" : "someone who can push to the repository"}, moves the job.`)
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
