// A job's steps as the page shows them: one row for each time the job was at a step.
//
// The job keeps its moves (`history`: when it left a step, and how) and, for the steps a worker runs, each try of
// the step (`runs`: when it began and ended, and what the agent did). A visit joins the two. A step a person does has
// a visit and no run; a step a worker tried and failed has a run and no move.
import type { HistoryEntry, JobDetail, Run, Usage } from "./job-data";

export type VisitState = "running" | "waiting" | "success" | "skipped" | "rejected" | "failed" | "dropped";

export type Visit = {
  key: string;
  step: string;
  state: VisitState;
  run: Run | null;
  entry: HistoryEntry | null;
  /** When the step began: the run's start, else when the job came to the step. */
  started: string | null;
  /** When it ended. Null while it goes on. */
  ended: string | null;
  usage: Usage | null;
  /** Tries of one visit share it: the job's version when the visit began. */
  group: string;
  /** 1 for the first time the job was at the step, 2 for the second. Tries of one visit share it. */
  number: number;
};

const at = (stamp: string | null): number => (stamp ? Date.parse(stamp) : Number.NaN);

/** Every visit of the job, oldest first. */
export function visitsOf(job: JobDetail): Visit[] {
  const waiting = new Map<string, Run[]>(); // the succeeded runs of each step, not yet matched to a move
  for (const run of job.runs) {
    if (run.status === "succeeded") waiting.set(run.step, [...(waiting.get(run.step) ?? []), run]);
  }
  const used = new Set<number>();
  const found: Omit<Visit, "number">[] = [];
  const group = (run: Run | null, key: string): string => (run ? `v${run.visit}` : key);
  let arrived: string | null = job.created_at;
  job.history.forEach((entry, index) => {
    // An agent's move is the end of one of its succeeded runs, in order; a person's move has no run.
    const run = !entry.skipped && entry.by?.startsWith("agent:") ? waiting.get(entry.step)?.shift() ?? null : null;
    if (run) used.add(run.id);
    found.push({
      group: group(run, `move:${index}`),
      key: `move:${index}`,
      step: entry.step,
      state: entry.skipped ? "skipped" : entry.to === "rejected" ? "rejected" : entry.outcome === null ? "failed" : "success",
      run,
      entry,
      started: run?.started_at ?? arrived,
      ended: entry.at,
      usage: entry.usage ?? run?.usage ?? null,
    });
    arrived = entry.at;
  });
  for (const run of job.runs) {
    if (used.has(run.id)) continue;
    found.push({
      group: group(run, ""),
      key: `run:${run.id}`,
      step: run.step,
      state: run.status === "succeeded" ? "success" : run.status,
      run,
      entry: null,
      started: run.started_at,
      ended: run.ended_at,
      usage: run.usage,
    });
  }
  const open = job.status === "running" || job.status === "waiting";
  if (open && !found.some((v) => v.step === job.step && v.state === "running" && v.run?.status === "running")) {
    found.push({
      group: `v${job.version}`, // a wait between tries is still the same visit
      key: "now",
      step: job.step,
      state: job.status === "waiting" ? "waiting" : "running",
      run: null,
      entry: null,
      started: arrived,
      ended: null,
      usage: null,
    });
  }
  found.sort((a, b) => (at(a.started) || 0) - (at(b.started) || 0));

  const counted = new Map<string, Map<string, number>>(); // step -> visit key -> its number
  return found.map((visit) => {
    const numbers = counted.get(visit.step) ?? new Map<string, number>();
    counted.set(visit.step, numbers);
    if (!numbers.has(visit.group)) numbers.set(visit.group, numbers.size + 1);
    return { ...visit, number: numbers.get(visit.group) ?? 1 };
  });
}

/** The visits to one step, oldest first. */
export const visitsTo = (visits: readonly Visit[], step: string): Visit[] => visits.filter((v) => v.step === step);

/** The visit a panel on `step` shows: the one whose run is `runId`, else the latest try of visit number `number`, else the step's latest. */
export function pickVisit(visits: readonly Visit[], step: string, runId: number | null, number: number | null = null): Visit | null {
  const mine = visitsTo(visits, step);
  const byRun = runId ? mine.find((v) => v.run?.id === runId) : undefined;
  const byNumber = number ? mine.filter((v) => v.number === number).pop() : undefined;
  return byRun ?? byNumber ?? mine[mine.length - 1] ?? null;
}

export const VISIT_LABEL: Record<VisitState, string> = {
  running: "running",
  waiting: "waiting for a person",
  success: "succeeded",
  skipped: "skipped",
  rejected: "rejected",
  failed: "failed",
  dropped: "result dropped",
};

/** "Visit 2 · try 1 · failed": a visit as the run picker names it. */
export function visitName(visit: Visit): string {
  return [`Visit ${visit.number}`, visit.run ? `try ${visit.run.attempt}` : null, VISIT_LABEL[visit.state]].filter(Boolean).join(" · ");
}

/** The seconds a step has taken in all its visits, to the moment given for one that is not over. */
export function secondsAt(visits: readonly Visit[], step: string, now = Date.now()): number {
  return visitsTo(visits, step).reduce((sum, v) => {
    const from = at(v.started);
    const to = v.ended ? at(v.ended) : now;
    return Number.isNaN(from) || Number.isNaN(to) ? sum : sum + Math.max(0, to - from) / 1000;
  }, 0);
}
