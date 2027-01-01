// What the Agents and Evals pages read from the API (/api/v1/agents, /api/v1/evals), and the one write they make.
//
// Each page asks for what it shows when it draws, and the dashboard asks again every few seconds while the
// page is open, so a deploy or an eval run made from the command line appears without a reload.
import { ApiError, createSlots, request as send } from "../lib/slots";
import type { Slot } from "../lib/slots";

const API = "/api/v1";
const enc = encodeURIComponent;

export type Status = "live" | "changed" | "not-deployed";
/** `remote`: it runs elsewhere, and the platform asks it over A2A. */
export type Kind = "default" | "extends" | "custom" | "remote";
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
  /** Empty for a remote agent. */
  model: string;
  /** The connection a remote agent is reached by, or null. */
  a2a: string | null;
  /** The connection agent.yaml names with `key:`, or null. */
  key: string | null;
  /** The connection the model's key comes from: `key`, else `<provider>_default`. */
  key_connection: string | null;
  /** The variable the worker falls back to when that connection is missing; null when the provider needs no key. */
  key_env: string | null;
  base_prompt: string;
  extra_prompt: string;
  tools: string[];
  outcomes: string[];
  /** By connection id: every read-only tool, or the tools named. */
  connections: Record<string, "read" | string[]>;
  max_steps: number;
  timeout_minutes: number | null;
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
export type PolicyEntry = { tools: string[]; except: string[]; writing: boolean };
export type Policy = {
  name: string;
  description: string;
  enabled: boolean;
  mode: "enforce" | "log";
  /** null: every agent. */
  agents: string[] | null;
  except: string[];
  teams: string[] | null;
  pipes: string[] | null;
  projects: string[] | null;
  permit: PolicyEntry[];
  forbid: PolicyEntry[];
  /** How many agents it is attached to by name. */
  matches: number;
  pipes_only: boolean;
};
export type Policies = { folder: boolean; mode: "enforce" | "log"; policies: Policy[]; problems: string[] };
export type ToolVerdict = {
  tool: string;
  status: "allowed" | "refused" | "no-permit" | "some-jobs";
  refused_by: string[];
  notes: { policy: string; where: string; part: string; log: boolean }[];
};
export type AgentPolicies = { folder: boolean; mode: "enforce" | "log"; policies: string[]; tools: ToolVerdict[]; problems: string[] };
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

const slots = createSlots();
export { ApiError };
export type { Slot };
export const beginDraw = slots.beginDraw;

export const listing = (): Slot<Listing> => slots.ask<Listing>("listing", `${API}/agents`);
export const detail = (name: string): Slot<AgentDetail> => slots.ask<AgentDetail>(`agent:${name}`, `${API}/agents/${enc(name)}`);
/** What a remote agent's card says, read by the platform at most every few minutes; or in `error` why it could not be. */
export type RemoteCard = { read_at: string; error: string } | { read_at: string; error: null; name: string; version: string; url: string; speaks: string; skills: string[] };
export const remoteCard = (name: string): Slot<RemoteCard> => slots.ask<RemoteCard>(`card:${name}`, `${API}/agents/${enc(name)}/card`);
export const policies = (): Slot<Policies> => slots.ask<Policies>("policies", `${API}/policies`);
export const agentPolicies = (name: string): Slot<AgentPolicies> => slots.ask<AgentPolicies>(`policies:${name}`, `${API}/policies/agents/${enc(name)}`);
export const runs = (): Slot<RunsListing> => slots.ask<RunsListing>("runs", `${API}/evals?limit=200`);
export const run = (id: number): Slot<RunDetail> => slots.ask<RunDetail>(`run:${id}`, `${API}/evals/${id}`);

/** Ask again for everything the last draw used. Called every few seconds while an Agents or Evals page is open. */
export const refresh = slots.refresh;

// ---- deploy ----
export type DeployState = { state: "deploying" } | { state: "failed"; message: string; problems: string[] } | { state: "done"; text: string };
const deploys = new Map<string, DeployState>();
const NOTICE_MS = 8000;

export const deployState = (name: string): DeployState | undefined => deploys.get(name);

/** Deploy the draft in the home. ``evalRun`` is a passing run of this very version, or null. */
export async function deploy(name: string, evalRun: number | null): Promise<void> {
  deploys.set(name, { state: "deploying" });
  slots.redraw();
  try {
    const answer = await send<{ changed: boolean; deployment: Deployment }>("POST", `${API}/agents/${enc(name)}/deploy`, { eval_run: evalRun });
    const version = answer.deployment.version;
    deploys.set(name, { state: "done", text: answer.changed ? `${name} deployed as v${version}.` : `${name} is already deployed as v${version}: nothing changed.` });
    setTimeout(() => {
      if (deploys.get(name)?.state === "done") {
        deploys.delete(name);
        slots.redraw();
      }
    }, NOTICE_MS);
  } catch (error) {
    deploys.set(name, error instanceof ApiError
      ? { state: "failed", message: error.message, problems: error.problems }
      : { state: "failed", message: String(error), problems: [] });
  }
  refresh();
  slots.redraw();
}

/** Forget a failed deploy, once the reader has seen it. */
export function dismissDeploy(name: string): void {
  deploys.delete(name);
  slots.redraw();
}
