// What the Jobs pages read from the API (/api/v1/jobs, and /projects.json for the New job form), and the two
// writes they make: create a job, and report a step's outcome.
//
// Each page asks for what it shows when it draws, and the dashboard asks again every few seconds while the
// page is open, so a job moved by the worker or from a coding tool appears without a reload.
import { ApiError, createSlots, request } from "../lib/slots";
import type { Slot } from "../lib/slots";
import type { Budget } from "./budgets";
import type { Desk, DeskListing } from "./desks";

const API = "/api/v1";
const enc = encodeURIComponent;

export { ApiError };
export type { Slot };
export type Status = "running" | "waiting" | "done" | "rejected" | "failed";
/** The GitHub issue or Jira ticket a job was made from. */
export type IssueRef = {
  source: "github" | "jira";
  /** `12` on GitHub, `ABC-12` in Jira. */
  key: string;
  url: string;
  /** A GitHub login, or a Jira account id: show `author_name` when there is one. */
  author: string;
  author_name: string;
};
/** The pull request a build opened for the job's branch. */
export type PullRef = { number: number; url: string };
/** How urgent a job is, the most urgent first: workers take jobs in this order. */
export const PRIORITIES = ["urgent", "high", "normal", "low"] as const;
export type Priority = (typeof PRIORITIES)[number];
/** How hard a job's agents think. "default" leaves it to each model. */
export const EFFORTS = ["default", "low", "medium", "high"] as const;
export type Effort = (typeof EFFORTS)[number];
export type Job = {
  id: number;
  key: string;
  /** The job's place in its project: shown as `hello-world #3`. The id is only what addresses and API routes use. */
  number: number;
  /** Null for a job made by hand. */
  issue: IssueRef | null;
  project: string;
  pipe: string;
  title: string;
  status: Status;
  step: string;
  step_type: string;
  /** The branch the job's builds commit to, once the first one has. */
  branch: string | null;
  /** Null until a build opens one (and always, when the build step says `pr: none`). */
  pr: PullRef | null;
  /** Why a running job is not moving (no agent for the step, no model key, a failed run being retried), or why the
   * job's comment on its GitHub issue could not be written. */
  note: string;
  /** An agent that runs elsewhere is doing the step now: `note` says how it goes. */
  with_remote: boolean;
  /** The repository's CI works on the job's commit: `note` says how far it is. */
  waiting_for_ci: boolean;
  /** Why the job's Jira ticket did not move with it. The job itself goes on. */
  issue_note: string;
  attempts: number;
  /** Who the job is assigned to: a username, `team:<id>`, or "" for nobody. */
  assignee: string;
  assignee_name: string;
  priority: Priority;
  effort: Effort;
  /** Who the job waits for, written as `assignee` is, `job:<id>`, or `jobs:` for its own sub jobs, "" for nobody.
   * Nothing moves it while it waits. */
  waiting_for: string;
  waiting_name: string;
  waiting_reason: string;
  waiting_by: string;
  waiting_by_name: string;
  waiting_since: string | null;
  /** The id of the job it waits for, when this user sees that one, and how that one stands. */
  waiting_job: number | null;
  waiting_status: Status | null;
  /** The job is with this user or a team of theirs. */
  mine: boolean;
  /** A worker holds the job right now. */
  working: boolean;
  /** The project's team, "" for none. */
  team: string;
  /** The last approval or rejection a person gave, null before one. */
  decided: Decision | null;
  created_at: string;
  finished_at: string | null;
  /** Which version of its pipe the job runs: a key of `Listing.pipes`. */
  pipe_digest: string;
};
export type Decision = { outcome: string; step: string; by: string; by_name: string };

/** What a step's agent used: set when an agent ended the step. */
export type Usage = {
  input_tokens: number;
  output_tokens: number;
  /** Of the input: what the provider served from its prompt cache. A run has them; a history entry does not. */
  cache_read_tokens?: number;
  /** Of the input: what the provider wrote to its prompt cache. */
  cache_write_tokens?: number;
};
export type RunStatus = "running" | "succeeded" | "failed" | "dropped";
/** One try of a step by a worker: what the Trace tab shows the work of. */
export type Run = {
  id: number;
  step: string;
  /** The job's version when the run began: the same step visited twice has two visits. */
  visit: number;
  attempt: number;
  agent: string;
  /** For a remote agent, `a2a:` and the name and version it gave. */
  model: string;
  remote: boolean;
  worker: string;
  status: RunStatus;
  outcome: string | null;
  error: string;
  started_at: string;
  ended_at: string | null;
  /** The tokens so far while the run goes on, and its total at the end. */
  usage: Usage | null;
  /** Dollars, estimated from the model's price when the tokens were written. Null for a model with no known price. */
  cost_usd: number | null;
  /** When retention removed the run's events (`[trace] keep_days`); the run and its tokens stay. */
  events_removed_at: string | null;
};
export type TraceKind = "text" | "tool" | "note" | "error";
/** One item of an agent's work. It keeps its `seq` for good and is changed in place: `rev` says when it last was. */
export type TraceEvent = { seq: number; rev: number; at: string; kind: TraceKind; data: Record<string, unknown> };
export type HistoryEntry = { step: string; outcome: string | null; to: string; at: string; reason: string; by: string | null; by_name: string; skipped: boolean; usage: Usage | null };
export type GraphStep = { name: string; type: string; enabled: boolean; skip: string | null; who: unknown; edges: { outcome: string; to: string; max: number | null }[] };
export type Graph = { pipeline: string; start: string; escalate_to: string; end_states: string[]; steps: GraphStep[] };
/** A job as its parent lists it. `id` is null for one this user does not see. */
export type SubJob = { id: number | null; key: string; project: string; number: number; title: string; status: Status; assignee_name: string; finished_at: string | null };
/** The job a sub job is part of, with its request. `id` is null when this user does not see it. */
export type ParentJob = { id: number | null; key: string; project: string; number: number; title: string; text: string };
/** A sub job an agent proposed: it opens when the step is approved. `project` is "" for one in this job's project, and
 * `team` is who would get it, "" for nobody. */
export type Proposed = { title: string; text: string; project: string; team: string; team_name: string };
export type JobDetail = Job & {
  parent: ParentJob | null;
  sub_jobs: SubJob[];
  /** Whether this user may answer the job's step. */
  may_answer: boolean;
  /** Whether this user may stop the job. False once it has finished. */
  may_stop: boolean;
  /** What the approval of the step opens. Empty at any other step. */
  proposed: Proposed[];
  /** Whether this user may let agents do this sub job, in place of the person it waits for. */
  may_run_pipe: boolean;
  /** The users and teams the job may be assigned to, or wait for. Both empty with sign-in off. */
  assignable: { username: string; name: string }[];
  assignable_teams: { team: string; name: string }[];
  text: string;
  version: number;
  taken: Record<string, number>;
  history: HistoryEntry[];
  runs: Run[];
  /** The outcomes the job's step takes now. Empty once the job has finished. */
  outcomes: string[];
  who: string | string[] | null;
  ask: string | null;
  shows: string | null;
  /** A person does the step, though it is not a human step: `manual: true` in the pipe, no worker runs its type yet,
   * or a worker could not tell how it ends, and `note` says why. */
  manual: boolean;
  /** The job waits for the sub jobs its `jobs` step opened: the step may be answered before they end, and "Continue" is
   * refused. */
  waits_at_jobs_step: boolean;
  /** The commit at the tip of the branch, as the platform last left it. */
  head_sha: string | null;
  files: { name: string; step: string; at: string }[];
  graph: Graph;
};
/** `pipes` is, for each `pipe_digest` in the list, the names of the pipe's steps that are switched on, in order. */
export type Listing = { jobs: Job[]; pipes: Record<string, string[]>; error: string | null };
/** An open job that needs something of the reader: it waits for them or a team of theirs, its step takes their answer,
 * or it is stuck until someone sees to the cause. */
export type JobAlert = Job & { need: "wait" | "answer" | "stuck" };
export type ProjectChoice = { name: string; pipes: string[]; default: string | null; problem: string | null };

const slots = createSlots();
export const beginDraw = slots.beginDraw;

/** The jobs of every project the user sees; with `desk` those of one job desk, or those assigned to the user. */
export const listing = (desk: number | "mine" | null = null): Slot<Listing> => {
  const only = desk === null ? "" : desk === "mine" ? "&assignee=me" : `&desk=${desk}`;
  return slots.ask<Listing>(`listing:${desk ?? "all"}`, `${API}/jobs?limit=200${only}`);
};
export const alerts = (): Slot<{ jobs: JobAlert[]; error: string | null }> => slots.ask("alerts", `${API}/alerts`);
export const budgetWarnings = (): Slot<{ budgets: Budget[] }> => slots.ask("budget-warnings", `${API}/budgets/warnings`);
export const desks = (): Slot<DeskListing> => slots.ask<DeskListing>("desks", `${API}/desks`);
export const detail = (id: number): Slot<JobDetail> => slots.ask<JobDetail>(`job:${id}`, `${API}/jobs/${id}`);
/** The text of a job's file. The API answers it as plain text, so it is read here, not as JSON. */
export const file = (id: number, name: string): Slot<string> => slots.ask<string>(`file:${id}:${name}`, `${API}/jobs/${id}/files/${enc(name)}`, true);
/** The projects a job can be made on, with their pipes. */
export const projects = (): Slot<{ projects: Record<string, unknown>[] }> => slots.ask("projects", "/projects.json");

/** Ask again for everything the last draw used. Called every few seconds while a Jobs page is open. */
export const refresh = slots.refresh;

/** The projects as the form offers them: each pipe name, and the one a job runs when none is named. */
export function choicesOf(found: { projects: Record<string, unknown>[] }): ProjectChoice[] {
  return found.projects.map((row) => {
    const pipes = (row.pipelines ?? {}) as { default?: string | null; pipelines?: { name: string }[] };
    return {
      name: String(row.name ?? row.id),
      pipes: (pipes.pipelines ?? []).map((pipe) => pipe.name),
      default: pipes.default ?? null,
      problem: typeof row.error === "string" ? row.error : row.pipelines ? null : "Its pipes could not be read.",
    };
  });
}

// ---- what the reader has typed, kept across redraws ----
export type ProposedDraft = { on: boolean; title: string; text: string; project: string; team: string };
export const drafts = {
  /** The New job form. `open` shows it. */
  job: { open: false, project: "", pipe: "", title: "", text: "", priority: "normal" as Priority, effort: "default" as Effort },
  /** The reply under a job: what is written with an outcome. */
  reply: { jobId: 0, text: "" },
  /** The proposed sub jobs as the approver leaves them, for one version of a job. */
  proposed: { key: "", rows: [] as ProposedDraft[] },
  /** The pipe a sub job is to run. */
  runPipe: { jobId: 0, pipe: "" },
  /** The "Wait for" form of a job, which `open` shows, and the note written when it goes on. */
  wait: { jobId: 0, open: false, to: "", reason: "", note: "" },
  /** The "Add sub job" form of a job, which `open` shows. A `priority` or an `effort` of "" is the job's own. */
  sub: { jobId: 0, open: false, title: "", text: "", to: "", pipe: "", priority: "" as Priority | "", effort: "" as Effort | "" },
  /** The "Stop" form of a job, which `open` shows. */
  stop: { jobId: 0, open: false, reason: "" },
};

// ---- the writes ----
export type Pending = { state: "sending" } | { state: "failed"; message: string };
const pending = new Map<string, Pending>();
const message = (error: unknown): string => (error instanceof Error ? error.message : String(error));

export const pendingOf = (key: string): Pending | undefined => pending.get(key);
export function dismiss(key: string): void {
  pending.delete(key);
  slots.redraw();
}

/** Make a job. Resolves to its id, or null with the reason in `pendingOf("new")`. */
export async function createJob(project: string, pipe: string, title: string, text: string, priority: Priority, effort: Effort): Promise<number | null> {
  pending.set("new", { state: "sending" });
  slots.redraw();
  try {
    const made = await request<JobDetail>("POST", `${API}/jobs`, { project, pipe: pipe || null, title, text, priority, effort });
    pending.delete("new");
    refresh();
    return made.id;
  } catch (error) {
    pending.set("new", { state: "failed", message: message(error) });
    slots.redraw();
    return null;
  }
}

/** End the job's step with an outcome. `step` is the step the page showed: the API refuses it if the job moved on. */
export async function report(job: JobDetail, outcome: string, text: string, subJobs: ProposedDraft[] | null = null): Promise<boolean> {
  const key = `report:${job.id}`;
  pending.set(key, { state: "sending" });
  slots.redraw();
  try {
    await request<JobDetail>("POST", `${API}/jobs/${job.id}/outcome`, {
      step: job.step, outcome, text,
      sub_jobs: subJobs && subJobs.filter((s) => s.on).map(({ title, text: needed, project, team }) => ({ title, text: needed, project, team })),
    });
    pending.delete(key);
    refresh();
    slots.redraw();
    return true;
  } catch (error) {
    pending.set(key, { state: "failed", message: message(error) });
    refresh(); // a job that moved on is shown as it is now, under the message
    slots.redraw();
    return false;
  }
}

/** Run a write, saying in `pendingOf(key)` that it goes on or why it failed. */
async function send(key: string, method: "POST" | "PUT", path: string, body: unknown): Promise<boolean> {
  let sent = false;
  pending.set(key, { state: "sending" });
  slots.redraw();
  try {
    await request<unknown>(method, path, body);
    pending.delete(key);
    sent = true;
  } catch (error) {
    pending.set(key, { state: "failed", message: message(error) });
  }
  refresh();
  slots.redraw();
  return sent;
}

/** A holder as the API takes one. */
const holder = (to: string): { username: string } | { team: string } =>
  to.startsWith("team:") ? { team: to.slice(5) } : { username: to };

/** What a job may wait for: a holder, or `job:<id>`. */
const waited = (to: string): { username: string } | { team: string } | { job: number } =>
  to.startsWith("job:") ? { job: Number(to.slice(4)) } : holder(to);

/** Assign the job to a user or a team, or with "" to nobody. */
export const assign = (id: number, to: string): Promise<boolean> =>
  send(`assign:${id}`, "PUT", `${API}/jobs/${id}/assignee`, holder(to));

export const prioritize = (id: number, priority: Priority): Promise<boolean> =>
  send(`priority:${id}`, "PUT", `${API}/jobs/${id}/priority`, { priority });

export const setEffort = (id: number, effort: Effort): Promise<boolean> =>
  send(`effort:${id}`, "PUT", `${API}/jobs/${id}/effort`, { effort });

/** Make the job wait for a user, a team or another job. */
export const wait = (id: number, to: string, reason: string): Promise<boolean> =>
  send(`wait:${id}`, "PUT", `${API}/jobs/${id}/waiting`, { ...waited(to), reason });

/** `waiting_for` of a job that waits for its own sub jobs. */
export const SUB_JOBS = "jobs:";

/** Open a job this one waits for. With no pipe a person answers it once, and no agent runs. */
export const openSubJob = (id: number, sub: { title: string; text: string; to: string; pipe: string; priority: Priority | ""; effort: Effort | "" }): Promise<boolean> =>
  send(`sub:${id}`, "POST", `${API}/jobs/${id}/sub-jobs`, { title: sub.title, text: sub.text, pipe: sub.pipe || null, priority: sub.priority || null, effort: sub.effort || null, ...holder(sub.to) });

/** Let agents do a sub job: it starts over on a pipe of its project, "" for the default one. */
export const runPipe = (id: number, pipe: string): Promise<boolean> =>
  send(`pipe:${id}`, "PUT", `${API}/jobs/${id}/pipe`, { pipe: pipe || null });

/** End the job's wait, with a note for its later steps. */
export const resume = (id: number, text: string): Promise<boolean> =>
  send(`wait:${id}`, "POST", `${API}/jobs/${id}/continue`, { text });

/** End the job as rejected, whatever its step. */
export const stop = (id: number, reason: string): Promise<boolean> =>
  send(`stop:${id}`, "POST", `${API}/jobs/${id}/stop`, { reason });

/** Put exactly these users on the desk by name. */
export const setDeskUsers = ({ id, name, projects, teams }: Desk, users: string[]): Promise<boolean> =>
  send(`desk:${id}`, "PUT", `${API}/desks/${id}`, { name, projects, teams, users });
