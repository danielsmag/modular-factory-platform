// Where in the Jobs pages a hash points: the list, a job, and the panel open beside the job's graph.
//
//   #/jobs                                          the list
//   #/jobs/<id>                                     a job: its graph and its history (<id> may be its key, MF-57)
//   #/jobs/<id>/steps/<step>?run=<run>&tab=<tab>    ... with a step's panel open (`file=` picks a file on the Files tab)
//   #/jobs/<id>/details                             ... with the job's own panel open
//
// The hash is all there is to the panel's state, so a reload or a shared link opens the same panel.

export type StepTab = "trace" | "answer" | "files" | "details";
export const STEP_TABS: readonly StepTab[] = ["trace", "answer", "files", "details"];

export type Panel =
  | { kind: "step"; step: string; run: number | null; visit: number | null; tab: StepTab | null; file: string | null }
  | { kind: "job" };
export type JobsRoute = { kind: "list" } | { kind: "job"; id: number; panel: Panel | null };

/** A job's key is this prefix and its id: `JOB_KEY_PREFIX` of the platform's `jobs/model.py`. */
const KEY_PREFIX = "MF-";
const KEY_PREFIX_PATTERN = new RegExp(`^${KEY_PREFIX}`, "i");
export const jobKey = (id: number): string => `${KEY_PREFIX}${id}`;

export function jobsRoute(hash: string): JobsRoute {
  const [path, query = ""] = hash.replace(/^#\/?/, "").split("?", 2);
  const parts = path.split("/").filter((p) => p.length);
  const id = Number(parts[1]?.replace(KEY_PREFIX_PATTERN, ""));
  if (parts[0] !== "jobs" || !Number.isInteger(id) || id <= 0) return { kind: "list" };
  const params = new URLSearchParams(query);
  if (parts[2] === "details") return { kind: "job", id, panel: { kind: "job" } };
  if (parts[2] === "steps" && parts[3]) {
    const run = Number(params.get("run"));
    const visit = Number(params.get("visit"));
    const tab = params.get("tab");
    return {
      kind: "job",
      id,
      panel: {
        kind: "step",
        step: safeDecode(parts[3]),
        run: Number.isInteger(run) && run > 0 ? run : null,
        visit: Number.isInteger(visit) && visit > 0 ? visit : null,
        tab: STEP_TABS.find((t) => t === tab) ?? null,
        file: params.get("file"),
      },
    };
  }
  return { kind: "job", id, panel: null };
}

function safeDecode(part: string): string {
  try {
    return decodeURIComponent(part);
  } catch {
    return part;
  }
}

export const jobHref = (id: number): string => `#/jobs/${id}`;
export const detailsHref = (id: number): string => `#/jobs/${id}/details`;

export function stepHref(id: number, step: string, opts: { run?: number | null; visit?: number | null; tab?: StepTab | null; file?: string | null } = {}): string {
  const query = new URLSearchParams();
  if (opts.run) query.set("run", String(opts.run));
  else if (opts.visit) query.set("visit", String(opts.visit));
  if (opts.tab) query.set("tab", opts.tab);
  if (opts.file) query.set("file", opts.file);
  const q = query.toString();
  return `#/jobs/${id}/steps/${encodeURIComponent(step)}${q ? `?${q}` : ""}`;
}

/** Go to a hash, as a new place in the history (opening a panel) or in place of this one (a tab, a file, closing). */
export function go(href: string, replace = false): void {
  if (location.hash === href) return;
  if (replace) location.replace(href);
  else location.hash = href;
}
