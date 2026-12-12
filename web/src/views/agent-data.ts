// What the Agents and Evals pages read from the API (/api/v1/agents, /api/v1/evals), and the one write they make.
//
// Each page asks for what it shows when it draws, and the dashboard asks again every few seconds while the
// page is open, so a deploy or an eval run made from the command line appears without a reload. A page is
// redrawn only when what came back is different from what it already has.
import { errorOf, WRITE_HEADERS } from "../lib/api";

const API = "/api/v1";
const enc = encodeURIComponent;

export type Status = "live" | "changed" | "not-deployed";
export type Kind = "default" | "extends" | "custom";
export type Deployment = { id: number; name: string; version: number; content_hash: string; eval_run_id: number | null; deployed_at: string };
export type RunSummary = {
  id: number;
  agent: string;
  content_hash: string;
  model: string;
  passed: number;
  total: number;
  pass_rate: number;
  required_rate: number;
  ok: boolean;
  source: string;
  started_at: string;
  seconds: number;
};
export type Agent = {
  name: string;
  kind: Kind;
  description: string;
  extends: string | null;
  model: string;
  base_prompt: string;
  extra_prompt: string;
  tools: string[];
  outcomes: string[];
  max_steps: number;
  source: string;
  content_hash: string;
  status: Status;
  case_count: number;
  required_rate: number;
  deployed: Deployment | null;
  /** The newest eval run. `stale` when it ran an older version of the draft than the one in the home. */
  last_eval: (RunSummary & { stale: boolean }) | null;
};
export type Problem = { agent: string; message: string };
export type Listing = { agents: Agent[]; problems: Problem[]; store_error: string | null; app_version: string };
export type EvalCase = { name: string; input: string; expect: { outcome: string | null; contains: string[]; tools: string[]; judge: string | null } };
export type AgentDetail = Agent & {
  files: Record<string, string>;
  cases: EvalCase[];
  deployments: (Deployment & { eval: RunSummary | null })[];
  runs: RunSummary[];
  store_error: string | null;
};
export type RunsListing = { runs: RunSummary[]; error: string | null };
export type CheckKind = "run" | "outcome" | "contains" | "tools" | "judge";
export type CaseResult = {
  name: string;
  passed: boolean;
  checks: { kind: CheckKind; passed: boolean; detail: string }[];
  text: string;
  outcome: string | null;
  tool_calls: { name: string; args: Record<string, unknown> }[];
  seconds: number;
};
export type RunDetail = RunSummary & { cases: CaseResult[] };

export class ApiError extends Error {
  constructor(message: string, readonly problems: string[] = [], readonly status = 0) {
    super(message);
  }
}

/** One thing the page asked for: on its way, here, or refused. */
export type Slot<T> = { state: "loading" } | { state: "ready"; data: T; raw: string } | { state: "failed"; message: string; status: number };

async function request<T>(method: "GET" | "POST", path: string, body?: unknown): Promise<T> {
  let res: Response;
  try {
    res = await fetch(API + path, {
      method,
      cache: "no-store",
      headers: method === "GET" ? {} : WRITE_HEADERS,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("The platform did not answer.");
  }
  const data: unknown = await res.json().catch(() => null);
  if (!res.ok) {
    const { message, problems } = errorOf(data, `${method} ${API}${path} answered ${res.status}`);
    throw new ApiError(message, problems, res.status);
  }
  return data as T;
}

// ---- what the page asked for, by key ----
const slots = new Map<string, Slot<unknown>>();
/** What the last draw used, so the next refresh asks for exactly that. */
let used = new Map<string, () => Promise<void>>();
let redraw: () => void = () => {};

async function fetchInto<T>(key: string, path: string, again: boolean): Promise<void> {
  const before = slots.get(key) as Slot<T> | undefined;
  try {
    const data = await request<T>("GET", path);
    const raw = JSON.stringify(data);
    if (before?.state === "ready" && before.raw === raw) return; // nothing new: nothing to redraw
    slots.set(key, { state: "ready", data, raw });
  } catch (error) {
    if (again && before?.state === "ready") return; // a refresh that failed keeps what is on the page
    slots.set(key, { state: "failed", message: error instanceof Error ? error.message : String(error), status: error instanceof ApiError ? error.status : 0 });
  }
  redraw();
}

function ask<T>(key: string, path: string): Slot<T> {
  used.set(key, () => fetchInto<T>(key, path, true));
  const found = slots.get(key) as Slot<T> | undefined;
  if (found) return found;
  const loading: Slot<T> = { state: "loading" };
  slots.set(key, loading);
  void fetchInto<T>(key, path, false);
  return loading;
}

/** Call first in a draw: it says what the draw is for, and how to redraw it. */
export function beginDraw(redrawPage: () => void): void {
  redraw = redrawPage;
  used = new Map();
}

export const listing = (): Slot<Listing> => ask<Listing>("listing", "/agents");
export const detail = (name: string): Slot<AgentDetail> => ask<AgentDetail>(`agent:${name}`, `/agents/${enc(name)}`);
export const runs = (): Slot<RunsListing> => ask<RunsListing>("runs", "/evals?limit=200");
export const run = (id: number): Slot<RunDetail> => ask<RunDetail>(`run:${id}`, `/evals/${id}`);

/** Ask again for everything the last draw used. Called every few seconds while an Agents or Evals page is open. */
export function refresh(): void {
  for (const again of used.values()) void again();
}

// ---- deploy ----
export type DeployState = { state: "deploying" } | { state: "failed"; message: string; problems: string[] } | { state: "done"; text: string };
const deploys = new Map<string, DeployState>();
const NOTICE_MS = 8000;

export const deployState = (name: string): DeployState | undefined => deploys.get(name);

/** Deploy the draft in the home. ``evalRun`` is a passing run of this very version, or null. */
export async function deploy(name: string, evalRun: number | null): Promise<void> {
  deploys.set(name, { state: "deploying" });
  redraw();
  try {
    const answer = await request<{ changed: boolean; deployment: Deployment }>("POST", `/agents/${enc(name)}/deploy`, { eval_run: evalRun });
    const version = answer.deployment.version;
    deploys.set(name, { state: "done", text: answer.changed ? `${name} deployed as v${version}.` : `${name} is already deployed as v${version}: nothing changed.` });
    setTimeout(() => {
      if (deploys.get(name)?.state === "done") {
        deploys.delete(name);
        redraw();
      }
    }, NOTICE_MS);
  } catch (error) {
    deploys.set(name, error instanceof ApiError
      ? { state: "failed", message: error.message, problems: error.problems }
      : { state: "failed", message: String(error), problems: [] });
  }
  refresh();
  redraw();
}

/** Forget a failed deploy, once the reader has seen it. */
export function dismissDeploy(name: string): void {
  deploys.delete(name);
  redraw();
}
