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

/** The approver's copy of what the agent proposed. A new version of the job starts it over. */
function proposedDraft(job: JobDetail): data.ProposedDraft[] {
  const draft = data.drafts.proposed;
  const key = `${job.id}:${job.version}`;
  if (draft.key !== key) Object.assign(draft, { key, rows: job.proposed.map((p) => ({ on: true, title: p.title, text: p.text, project: p.project, team: p.team })) });
  return draft.rows;
}

/** The sub jobs the agent proposed, each to keep, change or leave out before the step is approved. */
function proposedList(job: JobDetail): HTMLElement | null {
  if (!job.proposed.length) return null;
  return el("fieldset", { class: "proposed" },
    el("legend", { text: "Sub jobs that open when you approve" }),
    el("p", { class: "sub", text: "The agent proposes these for other teams. This job then waits until they are done." }),
    proposedDraft(job).map((row, at) => el("div", { class: "proposed-row" },
      el("input", {
        type: "checkbox", checked: row.on, "aria-label": `Open "${row.title}"`, "data-focus": `proposed-on:${at}`,
        onchange: (ev: Event) => { row.on = (ev.target as HTMLInputElement).checked; },
      }),
      el("div", { class: "proposed-fields" },
        field("Title", el("input", {
          type: "text", value: row.title, maxlength: 200, "data-focus": `proposed-title:${at}`,
          oninput: (ev: Event) => { row.title = (ev.target as HTMLInputElement).value; },
        })),
        field(row.project ? `Team, for a change in ${row.project}` : "Team", el("select", {
          "data-focus": `proposed-team:${at}`,
          onchange: (ev: Event) => { row.team = (ev.target as HTMLSelectElement).value; },
        }, row.team ? null : el("option", { value: "", text: "Choose a team…", selected: true }),
        job.assignable_teams.map((t) => el("option", { value: t.team, text: t.name, selected: t.team === row.team })))),
        field("What is needed", el("textarea", {
          rows: 3, "data-focus": `proposed-text:${at}`,
          oninput: (ev: Event) => { row.text = (ev.target as HTMLTextAreaElement).value; },
        }, row.text))))));
}

/** The other way to do a sub job: agents of its project's pipe, in place of the person who answers. */
function runPipeBox(job: JobDetail): HTMLElement | null {
  if (!job.may_run_pipe) return null;
  const draft = data.drafts.runPipe;
  if (draft.jobId !== job.id) Object.assign(draft, { jobId: job.id, pipe: "" });
  const listed = data.projects();
  const choice = listed.state === "ready" ? data.choicesOf(listed.data).find((p) => p.name === job.project) : undefined;
  const key = `pipe:${job.id}`;
  return el("div", { class: "run-pipe" },
    el("h3", { text: "Or let agents do it" }),
    el("p", { class: "sub", text: `The job starts over on a pipe of ${job.project}: its agents work in that repository, and spend tokens. The job that asked waits until it is done.` }),
    failure(key, "Not started"),
    el("div", { class: "conn-actions" },
      field("Pipe", el("select", {
        "data-focus": "run-pipe-name",
        onchange: (ev: Event) => { draft.pipe = (ev.target as HTMLSelectElement).value; },
      }, el("option", { value: "", text: choice?.default ?? "The project's default", selected: !draft.pipe }),
      (choice?.pipes ?? []).filter((name) => name !== choice?.default).map((name) => el("option", { value: name, text: name, selected: draft.pipe === name })))),
      el("button", {
        type: "button", class: "btn", "data-focus": "run-pipe", text: "Run the pipe", disabled: data.pendingOf(key)?.state === "sending",
        onclick: () => void data.runPipe(job.id, draft.pipe),
      })));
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
    if (await data.report(job, outcome, reply.text, outcome === "APPROVE" && job.proposed.length ? proposedDraft(job) : null)) reply.text = "";
  };
  return el("div", { class: "job-reply" },
    el("h3", { text: person ? `Waiting for ${whoText(job.who) || "a person"}` : `Report how ${job.step} ended` }),
    person ? el("p", { class: "sub", text: job.ask ? sentence(job.ask)
      : job.manual && job.step_type === "checks" && job.note ? "No worker could tell how the checks ended. Look at the commit, then answer here."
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
      : person ? null : job.step_type === "checks" ? el("p", { class: "sub", text: "A worker checks the job's commit: the repository's CI, the step's commands, or both. The step ends by itself. Answer here only to go on without the checks." })
      : job.with_remote ? el("p", { class: "sub", text: "An agent that runs elsewhere is doing this step. Answer here only to go on without it: its task is then cancelled." }) : el("p", { class: "sub" }, "A worker runs this step when an agent named ", el("code", { text: job.step_type === "review" ? "reviewer" : job.step }),
      " is deployed. To do the step another way, report the outcome here: it moves the job on."),
    proposedList(job),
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
    }))),
    runPipeBox(job));
}
