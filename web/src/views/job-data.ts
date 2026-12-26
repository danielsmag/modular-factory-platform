// What the Jobs pages read from the API (/api/v1/jobs, and /projects.json for the New job form), and the two
// writes they make: create a job, and report a step's outcome.
//
// Each page asks for what it shows when it draws, and the dashboard asks again every few seconds while the
// page is open, so a job moved by the worker or from a coding tool appears without a reload.
import { ApiError, createSlots, request } from "../lib/slots";
import type { Slot } from "../lib/slots";
import type { DeskListing } from "./desks";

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
export type Job = {
  id: number;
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
  /** Why the job's Jira ticket did not move with it. The job itself goes on. */
  issue_note: string;
  attempts: number;
  /** A worker holds the job right now. */
  working: boolean;
  /** The project's team, "" for none. */
  team: string;
  /** The last approval or rejection a person gave, null before one. */
  decided: Decision | null;
  created_at: string;
  finished_at: string | null;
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
  model: string;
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
export type JobDetail = Job & {
  /** Whether this user may answer the job's step. */
  may_answer: boolean;
  text: string;
  pipe_digest: string;
  version: number;
  taken: Record<string, number>;
  history: HistoryEntry[];
  runs: Run[];
  /** The outcomes the job's step takes now. Empty once the job has finished. */
  outcomes: string[];
  who: string | string[] | null;
  ask: string | null;
  shows: string | null;
  /** A person does the step, though it is not a human step: `manual: true` in the pipe, or no worker runs its type yet. */
  manual: boolean;
  /** The commit at the tip of the branch, as the platform last left it. */
  head_sha: string | null;
  files: { name: string; step: string; at: string }[];
  graph: Graph;
};
export type Listing = { jobs: Job[]; error: string | null };
export type ProjectChoice = { name: string; pipes: string[]; default: string | null; problem: string | null };

const slots = createSlots();
export const beginDraw = slots.beginDraw;

/** The jobs of every project the user sees, or with `desk` those of one job desk. */
export const listing = (desk: number | null = null): Slot<Listing> =>
  slots.ask<Listing>(`listing:${desk ?? "all"}`, `${API}/jobs?limit=200${desk === null ? "" : `&desk=${desk}`}`);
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
export const drafts = {
  /** The New job form. `open` shows it. */
  job: { open: false, project: "", pipe: "", title: "", text: "" },
  /** The reply under a job: what is written with an outcome. */
  reply: { jobId: 0, text: "" },
};

// ---- the two writes ----
export type Pending = { state: "sending" } | { state: "failed"; message: string };
const pending = new Map<string, Pending>();
const message = (error: unknown): string => (error instanceof Error ? error.message : String(error));

export const pendingOf = (key: string): Pending | undefined => pending.get(key);
export function dismiss(key: string): void {
  pending.delete(key);
  slots.redraw();
}

/** Make a job. Resolves to its id, or null with the reason in `pendingOf("new")`. */
export async function createJob(project: string, pipe: string, title: string, text: string): Promise<number | null> {
  pending.set("new", { state: "sending" });
  slots.redraw();
  try {
    const made = await request<JobDetail>("POST", `${API}/jobs`, { project, pipe: pipe || null, title, text });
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
export async function report(job: JobDetail, outcome: string, text: string): Promise<boolean> {
  const key = `report:${job.id}`;
  pending.set(key, { state: "sending" });
  slots.redraw();
  try {
    await request<JobDetail>("POST", `${API}/jobs/${job.id}/outcome`, { step: job.step, outcome, text });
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
