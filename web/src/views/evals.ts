// Evals: a table of the eval runs `mfactory-cli eval` posted, and a page per run with every case, the checks
// it made and why one failed, the agent's answer, the tools it called, and the judge's reason.
//
// Routes: #/evals, #/evals/<id>.
import { el } from "../lib/dom";
import { ago, percent, plural, seconds, shortHash, when } from "../lib/format";
import { mdMode, mdModeBar, mdPreview } from "../lib/markdown-view";
import * as data from "./agent-data";
import type { CaseResult, Listing, RunDetail, RunSummary, Slot } from "./agent-data";
import { agentHref, modelCell, rateBar } from "./agents";

export type EvalRoute = { kind: "list" } | { kind: "run"; id: number };
type Options = { query: string; rerender: () => void };

/** Where in the Evals pages a hash points. */
export function evalRoute(hash: string): EvalRoute {
  const parts = hash.replace(/^#\/?/, "").split("/").filter((p) => p.length);
  const id = Number(parts[1]);
  return parts[0] === "evals" && Number.isInteger(id) && id > 0 ? { kind: "run", id } : { kind: "list" };
}

const runHref = (id: number): string => `#/evals/${id}`;

/** Whether a run tested the agent as it is now: "this version", "older", or nothing when the agent is gone. */
function versionChip(run: RunSummary, listing: Slot<Listing>): HTMLElement {
  if (listing.state !== "ready") return el("span", { class: "dim", text: "-" });
  const agent = listing.data.agents.find((a) => a.name === run.agent);
  if (!agent) return el("span", { class: "dim", title: "No agent has this name now.", text: "-" });
  return agent.content_hash === run.content_hash
    ? el("span", { class: "chip done", title: "It ran the agent as it is in the home now.", text: "this version" })
    : el("span", { class: "chip off", title: "The agent has changed since this run.", text: "older" });
}

function passPill(run: RunSummary): HTMLElement {
  return run.ok
    ? el("span", { class: "pill st-success", title: `It needed ${percent(run.required_rate)}.` }, el("i", { class: "dot" }), "Passed")
    : el("span", { class: "pill st-failed", title: `It needed ${percent(run.required_rate)}.` }, el("i", { class: "dot" }), "Failed");
}

// ---- the table of runs ----
function listView(slot: Slot<{ runs: RunSummary[]; error: string | null }>, listing: Slot<Listing>, options: Options): HTMLElement[] {
  const head = el("div", { class: "head" },
    el("div", {}, el("h1", { text: "Evals" }),
      el("p", { class: "sub" }, "Every run of an agent's eval cases that ", el("code", { text: "mfactory-cli eval" }), " posted to this platform.")),
    el("a", { class: "btn", href: "#/agents", text: "Agents" }));
  if (slot.state === "loading") return [head, el("p", { class: "dim", text: "Loading…" })];
  if (slot.state === "failed") return [head, el("p", { class: "error", text: `Could not load eval runs: ${slot.message}` })];
  const { runs, error } = slot.data;
  const q = options.query.trim().toLowerCase();
  const shown = runs.filter((run) => !q || [run.agent, run.model, `#${run.id}`].some((t) => t.toLowerCase().includes(q)));
  const open = (id: number): void => {
    location.hash = runHref(id);
  };
  const table = shown.length
    ? el("div", { class: "scroll" }, el("table", { class: "jobs evals-table" },
      el("thead", {}, el("tr", {}, ["Run", "Agent", "Pass rate", "Model", "Duration", "When", "Version"].map((t) => el("th", { scope: "col", text: t })))),
      el("tbody", {}, shown.map((run) => el("tr", {
        class: "link", tabindex: 0, "data-focus": `evalrow:${run.id}`,
        onclick: (ev: Event) => {
          if (!(ev.target as HTMLElement).closest("a")) open(run.id);
        },
        onkeydown: (ev: KeyboardEvent) => {
          if (ev.key === "Enter") open(run.id);
        },
      },
        el("td", {}, el("a", { class: "mono pname", href: runHref(run.id), text: `#${run.id}` })),
        el("td", {}, el("a", { class: "mono plink", href: agentHref(run.agent), text: run.agent })),
        el("td", {}, rateBar(run)),
        el("td", {}, modelCell(run.model)),
        el("td", { class: "mono dim", text: seconds(run.seconds) }),
        el("td", { class: "dim", title: when(run.started_at), text: ago(run.started_at) }),
        el("td", {}, versionChip(run, listing)))))))
    : el("div", { class: "empty" }, runs.length ? "No run matches." : ["No eval runs yet. ", el("code", { text: "mfactory-cli eval reviewer" }), " posts each run here."]);
  return [
    head,
    error ? el("div", { class: "banner bad", "aria-label": "Evals database" },
      el("div", {}, el("strong", { text: "Eval runs are not available" }), el("span", { text: ". They are kept in the platform database." })),
      el("div", { class: "mono wrap dim", text: error })) : null,
    el("div", { class: "panel flush" }, table),
  ].filter((node) => node !== null);
}

// ---- one run ----
/** Cases the reader opened or closed, by run and name, so a redraw does not undo it. */
const toggled = new Map<string, boolean>();

function mark(passed: boolean): HTMLElement {
  return el("span", { class: passed ? "check-mark good" : "check-mark bad" }, el("span", { "aria-hidden": "true", text: passed ? "✓" : "✗" }), el("span", { class: "sr", text: passed ? "passed" : "failed" }));
}

function argsText(args: Record<string, unknown>): string {
  const keys = Object.keys(args);
  return keys.length ? keys.map((k) => `${k}=${JSON.stringify(args[k])}`).join(", ") : "";
}

function caseCard(run: RunDetail, result: CaseResult, rerender: () => void): HTMLElement {
  const key = `${run.id}:${result.name}`;
  const failed = result.checks.filter((c) => !c.passed);
  const modeKey = `eval:${key}`;
  const answer = result.text.trim();
  const details = el("details", { class: `case ${result.passed ? "pass" : "fail"}`, open: toggled.get(key) ?? !result.passed },
    el("summary", { "data-focus": `case:${key}` },
      el("span", { class: `pill ${result.passed ? "st-success" : "st-failed"}` }, el("i", { class: "dot" }), result.passed ? "Pass" : "Fail"),
      el("span", { class: "case-name mono", text: result.name }),
      result.outcome ? el("span", { class: "chip mono", title: "The outcome the answer ended with", text: result.outcome }) : null,
      el("span", { class: "case-sum dim", text: failed.length ? `${failed.length} of ${plural(result.checks.length, "check")} failed` : plural(result.checks.length, "check") + " passed" }),
      el("span", { class: "case-time dim mono", text: seconds(result.seconds) })),
    el("div", { class: "case-body" },
      el("table", { class: "checks" },
        el("tbody", {}, result.checks.map((check) => el("tr", { class: check.passed ? "" : "ko" },
          el("td", {}, mark(check.passed)),
          el("td", {}, el("span", { class: "chip mono", text: check.kind })),
          el("td", { class: "wrap", text: check.detail }))))),
      el("div", { class: "case-cols" },
        el("div", {},
          el("div", { class: "head" }, el("h4", { text: "Answer" }), answer ? mdModeBar(modeKey, rerender) : null),
          answer
            ? (mdMode(modeKey) === "preview"
              ? mdPreview(answer, { focus: `eval-answer:${key}`, extra: "answer" })
              : el("pre", { class: "prompt answer md-source", tabindex: 0, "data-focus": `eval-answer:${key}`, text: answer }))
            : el("p", { class: "dim", text: "No answer: the run failed before the model answered." })),
        el("div", {},
          el("h4", { text: `Tool calls (${result.tool_calls.length})` }),
          result.tool_calls.length
            ? el("ul", { class: "calls" }, result.tool_calls.map((call) => el("li", { class: "mono" }, el("span", { class: "call-name", text: call.name }), el("span", { class: "dim", text: `(${argsText(call.args)})` }))))
            : el("p", { class: "dim", text: "It called no tools." })))));
  details.addEventListener("toggle", () => {
    toggled.set(key, details.open);
  });
  return details;
}

function runPage(id: number, listing: Slot<Listing>, rerender: () => void): HTMLElement[] {
  const crumbs = el("div", { class: "crumbs" }, el("a", { href: "#/evals", text: "Evals" }), " / ", el("span", { class: "mono", text: `#${id}` }));
  const slot = data.run(id);
  if (slot.state === "loading") return [crumbs, el("p", { class: "dim", text: "Loading…" })];
  if (slot.state === "failed") return [crumbs, el("div", { class: "notice", text: slot.status === 404 ? `There is no eval run #${id}.` : `Could not load run #${id}: ${slot.message}` })];
  const run = slot.data;
  const failedCases = run.cases.filter((c) => !c.passed).length;
  const card = (label: string, value: Node | string, title = ""): HTMLElement => el("div", { class: "kpi", title }, el("div", { class: "k", text: label }), el("div", { class: "v" }, value));
  return [
    crumbs,
    el("div", { class: "head agent-head" },
      el("div", {}, el("div", { class: "pipe-title" }, el("h1", { text: `Run #${run.id}` }), passPill(run)),
        el("p", { class: "sub" }, "Eval cases of ", el("a", { class: "mono plink", href: agentHref(run.agent), text: run.agent }), ", run by ", el("code", { text: "mfactory-cli" }), ". ",
          versionChip(run, listing), el("span", { class: "dim mono", title: run.content_hash, text: `  ${shortHash(run.content_hash)}` })))),
    el("div", { class: "kpis run-kpis" },
      card("Passed", el("span", { class: run.ok ? "good" : "bad-text", text: `${run.passed} of ${run.total} cases` }), `${percent(run.pass_rate)} of the cases passed.`),
      card("Needed", percent(run.required_rate), "The share of cases that must pass: the agent's pass_rate."),
      card("Model", modelCell(run.model)),
      card("Duration", el("span", { class: "mono", text: seconds(run.seconds) })),
      card("Started", el("span", { title: when(run.started_at), text: ago(run.started_at) })),
      card("Posted by", el("span", { class: "mono", text: run.source }))),
    el("div", { class: "block-head runs-cases" },
      el("h2", { text: `Cases (${run.cases.length})` }),
      el("span", { class: failedCases ? "bad-text" : "dim", text: failedCases ? `${failedCases} failed` : "all passed" })),
    el("div", { class: "cases" }, run.cases.map((result) => caseCard(run, result, rerender))),
  ];
}

/** The Evals pages for the route: the table of runs, or one run. */
export function evalsView(route: EvalRoute, options: Options): HTMLElement[] {
  data.beginDraw(options.rerender);
  const listing = data.listing();
  return route.kind === "run" ? runPage(route.id, listing, options.rerender) : listView(data.runs(), listing, options);
}
