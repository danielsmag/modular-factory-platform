// Agents: a table of every agent, and a page per agent with its settings, prompt, files, eval runs and deployments.
//
// An agent is a default the app ships, a folder in the home's agents/ that extends one, or a folder of its own.
// Editing a file changes only the draft; the system keeps using the last deployment until the agent is deployed.
//
// Routes: #/agents, #/agents/<name>, #/agents/<name>/<tab>, #/agents/<name>/code/<file>.
import { codeView, isYaml } from "../lib/code";
import { el } from "../lib/dom";
import { fileTree } from "../lib/file-tree";
import { ago, percent, plural, seconds, shortHash, versionLabel, when } from "../lib/format";
import { isMarkdown, mdMode, mdModeBar, mdPreview, resolveRelPath } from "../lib/markdown-view";
import * as data from "./agent-data";
import type { Agent, AgentDetail, AgentPolicies, Deployment, Listing, Problem, RunSummary, Slot, Status } from "./agent-data";

export type Tab = "overview" | "prompt" | "code" | "evals" | "deployments";
export type AgentRoute = { kind: "list" } | { kind: "agent"; name: string; tab: Tab; file: string };
type Options = { query: string; rerender: () => void };

const TABS: { id: Tab; label: string }[] = [
  { id: "overview", label: "Overview" },
  { id: "prompt", label: "Prompt" },
  { id: "code", label: "Code" },
  { id: "evals", label: "Evals" },
  { id: "deployments", label: "Deployments" },
];
const enc = encodeURIComponent;
const decode = (part: string): string => {
  try {
    return decodeURIComponent(part);
  } catch {
    return part;
  }
};

export function agentHref(name: string, tab: Tab = "overview", file = ""): string {
  const base = `#/agents/${enc(name)}`;
  if (tab === "overview") return base;
  return file ? `${base}/code/${file.split("/").map(enc).join("/")}` : `${base}/${tab}`;
}
export const runHref = (id: number): string => `#/evals/${id}`;

/** Where in the Agents pages a hash points. */
export function agentRoute(hash: string): AgentRoute {
  const parts = hash.replace(/^#\/?/, "").split("/").filter((p) => p.length).map(decode);
  if (parts[0] !== "agents" || parts.length < 2) return { kind: "list" };
  const tab = TABS.find((t) => t.id === parts[2])?.id ?? "overview";
  return { kind: "agent", name: parts[1], tab, file: tab === "code" ? parts.slice(3).join("/") : "" };
}

// ---- small pieces, shared with the Evals page ----
const STATUS: Record<Status, { cls: string; text: string; hint: string }> = {
  live: { cls: "st-success", text: "Live", hint: "The deployed version is the one in the home." },
  changed: { cls: "st-retry", text: "Changed since deploy", hint: "The files changed after the last deploy. The system still uses the deployed version." },
  "not-deployed": { cls: "st-queued", text: "Not deployed", hint: "Not deployed yet, so the system does not use it." },
};

export function statusPill(agent: Agent): HTMLElement {
  const s = agent.kind === "default" ? { cls: "st-success", text: "Live", hint: "A default agent ships with the app and is always live." } : STATUS[agent.status];
  return el("span", { class: `pill ${s.cls}`, title: s.hint }, el("i", { class: "dot" }), s.text);
}

function problemPill(): HTMLElement {
  return el("span", { class: "pill st-failed", title: "This draft cannot be loaded, so it is not used." }, el("i", { class: "dot" }), "Problem");
}

function kindChip(agent: Agent): HTMLElement {
  if (agent.kind === "extends") return el("span", { class: "chip kind" }, "Extends ", el("span", { class: "mono", text: agent.extends ?? "" }));
  return el("span", { class: "chip kind", text: agent.kind === "default" ? "Default" : agent.kind === "remote" ? "Remote" : "Custom" });
}

/** The agent's model, or for a remote agent the connection it is reached by. */
function runsOn(agent: Agent): HTMLElement {
  if (!agent.a2a) return modelCell(agent.model);
  return el("span", { title: "Runs elsewhere. The platform reaches it over A2A, with this connection." }, el("span", { class: "dim", text: "via " }), el("span", { class: "mono", text: agent.a2a }));
}

/** "claude-sonnet-5-5" for "anthropic:claude-sonnet-5-5"; the full text is the tooltip. */
export function modelCell(model: string): HTMLElement {
  return el("span", { class: "mono", title: model, text: model.includes(":") ? model.slice(model.indexOf(":") + 1) : model });
}

/** "3/4 · 3h ago", red when under the pass rate, with a note when it ran an older version of the agent. */
export function resultCell(run: (RunSummary & { stale?: boolean }) | null, withTime = true): HTMLElement {
  if (!run) return el("span", { class: "dim", text: "none" });
  const hint = `${percent(run.pass_rate)} passed; it needs ${percent(run.required_rate)}.` + (run.stale ? " It ran an older version of this agent." : "");
  return el("a", { class: "score-link", href: runHref(run.id), title: hint },
    el("span", { class: `score ${run.ok ? "ok" : "bad"}`, text: `${run.passed}/${run.total}` }),
    withTime ? el("span", { class: "dim", text: ` · ${ago(run.started_at)}` }) : null,
    run.stale ? el("span", { class: "chip off stale-chip", text: "older version" }) : null);
}

/** A bar for the share of cases that passed, with a tick where the agent's pass rate is. */
export function rateBar(run: RunSummary): HTMLElement {
  return el("a", { class: `rate ${run.ok ? "ok" : "bad"}`, href: runHref(run.id), title: `${percent(run.pass_rate)} passed; it needs ${percent(run.required_rate)}.` },
    el("span", { class: "rate-track", "aria-hidden": "true" },
      el("span", { class: "rate-fill", style: `width:${Math.round(run.pass_rate * 100)}%` }),
      el("span", { class: "rate-need", style: `left:${Math.round(run.required_rate * 100)}%` })),
    el("span", { class: "rate-text mono", text: `${run.passed}/${run.total}` }));
}

function deployedCell(agent: Agent, appVersion: string): HTMLElement {
  if (agent.kind === "default") return el("span", { class: "mono", title: "Ships with the app", text: `app ${versionLabel(appVersion)}` });
  if (!agent.deployed) return el("span", { class: "dim", text: "none" });
  return el("span", { title: when(agent.deployed.deployed_at) },
    el("span", { class: "mono", text: `v${agent.deployed.version}` }), el("span", { class: "dim", text: ` · ${ago(agent.deployed.deployed_at)}` }));
}

function chips(values: string[], cls = "chip"): HTMLElement[] {
  return values.map((v) => el("span", { class: `${cls} mono`, text: v }));
}

/** A problem without the file path it starts with, which the page already shows. */
function shortProblem(message: string, name: string): string {
  const prefix = `agents/${name}/`;
  return message.startsWith(prefix) ? message.slice(prefix.length) : message;
}

/** An API message as a sentence: it starts with a capital and ends with a full stop. */
function sentence(message: string): string {
  const text = message.trim();
  return text ? text[0].toUpperCase() + text.slice(1) + (/[.!?]$/.test(text) ? "" : ".") : text;
}

function notice(...kids: (Node | string)[]): HTMLElement {
  return el("div", { class: "notice" }, ...kids);
}

// ---- the table of agents ----
type Row = { name: string; agent: Agent | null; problems: string[] };

function rowsOf(listing: Listing): Row[] {
  const rows: Row[] = listing.agents.map((agent) => ({ name: agent.name, agent, problems: [] }));
  for (const problem of listing.problems) {
    const row = rows.find((r) => r.name === problem.agent);
    if (row) row.problems.push(problem.message);
    else rows.push({ name: problem.agent, agent: null, problems: [problem.message] });
  }
  // The home's own agents first, as they are what the reader edits; the defaults after.
  return rows.sort((a, b) => Number(a.agent?.kind === "default") - Number(b.agent?.kind === "default") || a.name.localeCompare(b.name));
}

function rowMatches(row: Row, query: string): boolean {
  const q = query.trim().toLowerCase();
  if (!q) return true;
  const a = row.agent;
  return [row.name, a?.description, a?.model, a?.a2a, a?.kind, a?.extends, a ? STATUS[a.status].text : "problem"].some((t) => (t ?? "").toLowerCase().includes(q));
}

function startHere(): HTMLElement {
  return el("div", { class: "panel start-here" },
    el("h3", { text: "Make your own agent" }),
    el("p", { class: "sub" }, "Add a folder to ", el("code", { text: "agents/" }), " in the home repository. The folder name is the agent's name. To build on a default, extend it with two files:"),
    el("div", { class: "start-files" },
      el("div", {}, el("div", { class: "mono dim start-path", text: "agents/reviewer/agent.yaml" }), codeView("extends: reviewer\nextra_prompt: extra.md", { yaml: true })),
      el("div", {}, el("div", { class: "mono dim start-path", text: "agents/reviewer/extra.md" }), mdPreview("This repository is a billing service.\nTreat any change to money arithmetic as high risk."))),
    el("p", { class: "sub" }, "Check it with ", el("code", { text: "mfactory-cli eval reviewer" }), ", then ", el("code", { text: "mfactory-cli agents deploy reviewer" }), "."));
}

function listView(slot: Slot<Listing>, options: Options): HTMLElement[] {
  const head = el("div", { class: "head" },
    el("div", {}, el("h1", { text: "Agents" }),
      el("p", { class: "sub" }, "The defaults the app ships, and the agents in ", el("code", { text: "agents/" }), " of this home. Editing a file changes only the draft: the system uses what is deployed.")),
    el("a", { class: "btn", href: "#/evals", text: "Eval runs" }));
  if (slot.state === "loading") return [head, el("p", { class: "dim", text: "Loading…" })];
  if (slot.state === "failed") return [head, el("p", { class: "error", text: `Could not load agents: ${slot.message}` })];
  const listing = slot.data;
  const rows = rowsOf(listing);
  const shown = rows.filter((row) => rowMatches(row, options.query));
  const broken = rows.filter((row) => row.problems.length);
  const problems = broken.length
    ? el("div", { class: "panel proj-problems agent-problems" },
      el("h3", { text: `${plural(broken.reduce((n, r) => n + r.problems.length, 0), "problem")} in agents/` }),
      el("ul", { class: "problems" }, broken.flatMap((row) => row.problems.map((message) => el("li", { class: "mono wrap" },
        el("a", { class: "plink", href: agentHref(row.name), text: row.name }), ": ", shortProblem(message, row.name))))))
    : null;
  const body = shown.map((row) => {
    const agent = row.agent;
    const open = (): void => {
      location.hash = agentHref(row.name);
    };
    return el("tr", {
      class: "link", tabindex: 0, "data-focus": `agentrow:${row.name}`,
      onclick: (ev: Event) => {
        if (!(ev.target as HTMLElement).closest("a")) open();
      },
      onkeydown: (ev: KeyboardEvent) => {
        if (ev.key === "Enter") open();
      },
    },
      el("td", { class: "wrap" },
        el("a", { class: "mono pname", href: agentHref(row.name), text: row.name }),
        el("div", { class: agent ? "dim" : "mono bad-text", text: agent ? agent.description || "No description" : shortProblem(row.problems[0] ?? "Not loaded.", row.name) })),
      el("td", {}, agent ? kindChip(agent) : el("span", { class: "dim", text: "-" })),
      el("td", {}, agent ? runsOn(agent) : el("span", { class: "dim", text: "-" })),
      el("td", { class: "mono", text: agent ? String(agent.tools.length) : "-" }),
      el("td", {}, agent ? statusPill(agent) : problemPill()),
      el("td", {}, agent ? resultCell(agent.last_eval) : el("span", { class: "dim", text: "-" })),
      el("td", {}, agent ? deployedCell(agent, listing.app_version) : el("span", { class: "dim", text: "-" })));
  });
  const table = shown.length
    ? el("div", { class: "scroll" }, el("table", { class: "jobs agents-table" },
      el("thead", {}, el("tr", {}, ["Name", "Kind", "Model", "Tools", "Status", "Last eval", "Deployed"].map((t) => el("th", { scope: "col", text: t })))),
      el("tbody", {}, body)))
    : el("div", { class: "empty", text: "No agent matches." });
  const own = rows.some((row) => row.agent?.kind !== "default");
  return [
    head,
    listing.store_error ? el("div", { class: "banner bad", "aria-label": "Agents database" },
      el("div", {}, el("strong", { text: "Deployments and eval runs are not available" }), el("span", { text: ". Agents are read from the home's files, but nothing can be deployed or compared." })),
      el("div", { class: "mono wrap dim", text: listing.store_error })) : null,
    problems,
    el("div", { class: "panel flush" }, table),
    own ? null : startHere(),
  ].filter((node) => node !== null);
}

// ---- one agent ----
function brokenPage(name: string, problems: Problem[]): HTMLElement[] {
  return [
    el("div", { class: "head agent-head" },
      el("div", {}, el("div", { class: "pipe-title" }, el("h1", { class: "mono", text: name }), problemPill()),
        el("p", { class: "sub" }, "This draft cannot be loaded, so the system does not use it. Fix the files in ", el("code", { text: `agents/${name}/` }), ".")),
      el("div", { class: "deploy-box" }, el("button", { type: "button", class: "btn primary", disabled: true, text: "Deploy" }),
        el("span", { class: "dim deploy-why", text: "Fix the problems first." }))),
    el("div", { class: "panel proj-problems agent-problems" },
      el("h3", { text: plural(problems.length, "problem") }),
      el("ul", { class: "problems" }, problems.map((p) => el("li", { class: "mono wrap", text: p.message })))),
  ];
}

/** The newest eval run, when it ran this version of the draft. */
function currentRun(agent: Agent): RunSummary | null {
  return agent.last_eval && !agent.last_eval.stale ? agent.last_eval : null;
}

function deploy(agent: AgentDetail): void {
  const run = currentRun(agent);
  if (run && !run.ok && !window.confirm(`The latest eval run of this version failed (${run.passed}/${run.total}; it needs ${percent(run.required_rate)}). Deploy ${agent.name} anyway?`)) return;
  void data.deploy(agent.name, run && run.ok ? run.id : null);
}

function deployBox(agent: AgentDetail): HTMLElement {
  if (agent.kind === "default") return el("div", { class: "deploy-box" }, el("span", { class: "managed", text: "Managed by the app" }));
  const busy = data.deployState(agent.name)?.state === "deploying";
  const reason = agent.store_error ? "Deploying needs the platform database." : agent.status === "live" ? `Deployed as v${agent.deployed?.version ?? "?"}: nothing has changed.` : "";
  const run = currentRun(agent);
  const hint = reason || agent.a2a ? "" : !run ? "No eval run of this version yet." : run.ok ? `Goes with eval run #${run.id}, which passed ${run.passed}/${run.total}.` : `Eval run #${run.id} failed (${run.passed}/${run.total}): you will be asked to confirm.`;
  return el("div", { class: "deploy-box" },
    el("button", { type: "button", class: "btn primary", disabled: busy || reason !== "", "data-focus": "deploy", onclick: () => deploy(agent), text: busy ? "Deploying…" : "Deploy" }),
    reason || hint ? el("span", { class: "dim deploy-why", text: reason || hint }) : null);
}

function deployNotice(name: string): HTMLElement | null {
  const state = data.deployState(name);
  if (state?.state === "done") return el("p", { class: "good deploy-done", role: "status", text: state.text });
  if (state?.state !== "failed") return null;
  return el("div", { class: "banner bad", role: "alert" },
    el("div", {}, el("strong", { text: "Not deployed" }), el("span", { text: `. ${sentence(state.message)}` }),
      el("button", { type: "button", class: "btn banner-close", text: "Dismiss", onclick: () => data.dismissDeploy(name) })),
    state.problems.length ? el("ul", { class: "problems" }, state.problems.map((p) => el("li", { class: "mono wrap", text: p }))) : null);
}

function overviewTab(agent: AgentDetail, appVersion: string): HTMLElement[] {
  const kv = (key: string, value: Node | string): HTMLElement[] => [el("dt", { text: key }), el("dd", {}, value)];
  const none = (text: string): HTMLElement => el("span", { class: "dim", text });
  return [
    el("div", { class: "panel" },
      el("h2", { text: "Settings" }),
      el("dl", { class: "kv agent-kv" },
        kv(agent.a2a ? "Runs elsewhere" : "Model", runsOn(agent)),
        kv("Outcomes", agent.outcomes.length ? el("span", { class: "chips" }, chips(agent.outcomes)) : none("none: the answer is free text")),
        ...(agent.a2a ? kv("Waits for", `${agent.timeout_minutes ?? 60} minutes, for one answer`) : [
        kv("Tools", agent.tools.length ? el("span", { class: "chips" }, chips(agent.tools)) : none("none")),
        kv("Connections", Object.keys(agent.connections).length
          ? el("span", { class: "chips" }, chips(Object.entries(agent.connections).map(([id, use]) => `${id}: ${use === "read" ? "read" : use.join(", ")}`)))
          : none("none")),
        kv("Max steps", String(agent.max_steps)),
        kv("Extends", agent.extends ? el("span", {}, el("span", { class: "mono", text: agent.extends }), el("span", { class: "dim", text: " (a default agent)" })) : none("nothing")),
        ].flat()),
        kv("Folder", el("span", { class: "mono", text: agent.source === "built-in" ? "built in to the app" : agent.source })),
        kv("Content hash", el("span", { class: "mono", title: agent.content_hash, text: shortHash(agent.content_hash) })),
        ...(agent.a2a ? [] : [
          ...kv("Eval cases", `${agent.case_count}, passing at ${percent(agent.required_rate)}`),
          ...kv("Last eval", resultCell(agent.last_eval)),
        ]),
        kv("Deployed", agent.kind === "default" ? el("span", { class: "mono", text: `app ${versionLabel(appVersion)}, always live` }) : agent.deployed
          ? el("span", { title: when(agent.deployed.deployed_at) }, el("span", { class: "mono", text: `v${agent.deployed.version}` }), el("span", { class: "dim", text: `, ${ago(agent.deployed.deployed_at)}` }))
          : none("not yet")))),
    agent.kind === "default"
      ? el("div", { class: "panel" }, el("h3", { text: "A default agent" }),
        el("p", { class: "sub" }, "It ships with the app and changes only with a release. To change it for this home, make ", el("code", { text: `agents/${agent.name}/` }),
          " with ", el("code", { text: `extends: ${agent.name}` }), ", and add to its prompt and tools."))
      : el("div", { class: "panel" }, el("h3", { text: "From the command line" }),
        el("p", { class: "sub" }, agent.a2a ? "Deploy after a change here. A change of the agent itself needs nothing:" : "Run the eval cases after a change, then deploy:"),
        el("pre", { class: "cli-lines" }, `${agent.a2a ? "" : `mfactory-cli eval ${agent.name}\n`}mfactory-cli agents deploy ${agent.name}`)),
  ];
}

/** Who answers at a remote agent's connection, as its own card says. */
function cardPanel(agent: AgentDetail): HTMLElement | null {
  if (!agent.a2a) return null;
  const slot = data.remoteCard(agent.name);
  const row = (key: string, value: Node | string): HTMLElement[] => [el("dt", { text: key }), el("dd", {}, value)];
  const body = slot.state === "loading" ? el("p", { class: "dim", text: "Loading…" })
    : slot.state === "failed" ? el("p", { class: "error", text: `Could not load its card: ${slot.message}` })
      : slot.data.error !== null ? el("p", { class: "error wrap", text: sentence(slot.data.error) })
        : el("dl", { class: "kv agent-kv" },
          row("Name", slot.data.name),
          row("Version", el("span", { class: "mono", text: slot.data.version || "none" })),
          row("Address", el("span", { class: "mono wrap", text: slot.data.url })),
          row("Speaks", el("span", { class: "mono", text: `A2A, ${slot.data.speaks}` })),
          row("Skills", slot.data.skills.length ? el("span", { class: "chips" }, slot.data.skills.map((s) => el("span", { class: "chip", text: s }))) : el("span", { class: "dim", text: "none" })));
  return el("div", { class: "panel" },
    el("div", { class: "head" }, el("h2", { text: "Its card" }),
      slot.state === "ready" ? el("span", { class: "dim", title: when(slot.data.read_at), text: `read ${ago(slot.data.read_at)}` }) : null),
    body);
}

const VERDICT: Record<AgentPolicies["tools"][number]["status"], string> = {
  "allowed": "Allowed", "refused": "Refused", "no-permit": "Refused: no policy permits it", "some-jobs": "Permitted on some jobs only",
};

function policiesPanel(name: string): HTMLElement | null {
  const slot = data.agentPolicies(name);
  if (slot.state !== "ready" || !slot.data.folder) return null;
  const found = slot.data;
  const note = (n: AgentPolicies["tools"][number]["notes"][number]): string =>
    `${n.log || found.mode === "log" ? "Would be refused" : "Refused"} by ${n.policy}${n.part ? `, ${n.part}` : ""}${n.where ? `, on ${n.where}` : ""}`;
  return el("div", { class: "panel flush" },
    el("div", { class: "panel-title" }, el("h3", { text: "Policies" }),
      el("span", { class: "dim" }, found.mode === "log" ? "Log only: nothing is refused. " : "", el("a", { class: "plink", href: "#/policies", text: found.policies.join(", ") || "none applies" }))),
    found.problems.length ? el("p", { class: "error", text: "A policy file cannot be read, so no agent step runs." }) : null,
    found.tools.length
      ? el("div", { class: "scroll" }, el("table", { class: "jobs" },
        el("thead", {}, el("tr", {}, ["Tool", "On every job", "Also"].map((t) => el("th", { scope: "col", text: t })))),
        el("tbody", {}, found.tools.map((t) => el("tr", {},
          el("td", { class: "mono", text: t.tool }),
          el("td", { text: t.status === "refused" ? `${found.mode === "log" ? "Would be refused" : "Refused"} by ${t.refused_by.join(", ")}` : VERDICT[t.status] }),
          el("td", { class: "wrap dim" }, t.notes.map((n) => el("div", { text: note(n) }))))))))
      : el("div", { class: "empty", text: "This agent has no tools." }));
}

function promptBlock(title: string, note: string, text: string, key: string, rerender: () => void): HTMLElement {
  const lines = text.replace(/\n$/, "").split("\n").length;
  return el("div", { class: "panel prompt-panel" },
    el("div", { class: "head" },
      el("div", {}, el("h3", { text: title }), el("p", { class: "sub", text: note })),
      el("div", { class: "code-bar-tools" }, mdModeBar(key, rerender), el("span", { class: "dim mono", text: plural(lines, "line") }))),
    mdMode(key) === "preview"
      ? mdPreview(text, { focus: `prompt:${key}` })
      : el("pre", { class: "prompt md-source", tabindex: 0, "data-focus": `prompt:${key}`, text }));
}

function promptTab(agent: AgentDetail, rerender: () => void): HTMLElement[] {
  const blocks = agent.extra_prompt
    ? [promptBlock(`From the default "${agent.extends ?? ""}"`, "Kept as it ships with the app.", agent.base_prompt, `prompt:${agent.name}:base`, rerender),
      promptBlock("Added by this agent", "Appended after the default's prompt.", agent.extra_prompt, `prompt:${agent.name}:extra`, rerender)]
    : [promptBlock("Prompt", agent.kind === "default" ? "As the app ships it." : "As written in this agent's folder.", agent.base_prompt, `prompt:${agent.name}:base`, rerender)];
  return [
    ...blocks,
    agent.outcomes.length
      ? el("p", { class: "sub" }, "When it runs, the model is also asked to end its answer with ", el("code", { text: "OUTCOME:" }), " and one of ", ...agent.outcomes.flatMap((o, i) => [i ? ", " : "", el("code", { text: o })]), ".")
      : null,
  ].filter((node) => node !== null);
}

function codeTab(agent: AgentDetail, route: Extract<AgentRoute, { kind: "agent" }>, rerender: () => void): HTMLElement {
  const paths = Object.keys(agent.files).sort((a, b) => Number(b === "agent.yaml") - Number(a === "agent.yaml") || a.localeCompare(b));
  if (!paths.length) return el("div", { class: "empty", text: "This agent has no files." });
  const chosen = paths.includes(route.file) ? route.file : paths[0];
  const text = agent.files[chosen];
  const lines = text.replace(/\n$/, "").split("\n").length;
  const md = isMarkdown(chosen);
  const modeKey = `agent:${agent.name}:${chosen}`;
  const preview = md && mdMode(modeKey) === "preview";
  const known = new Set(paths);
  const body = preview
    ? mdPreview(text, {
      focus: "agentcode",
      resolveHref: (href) => {
        const next = resolveRelPath(chosen, href);
        return next && known.has(next) ? agentHref(agent.name, "code", next) : null;
      },
    })
    : codeView(text, { yaml: isYaml(chosen), focus: "agentcode" });
  return el("div", { class: "agent-code" },
    el("nav", { class: "panel agent-files", "aria-label": "Files" },
      el("div", { class: "side2-title", text: "Files" }),
      fileTree(paths.map((path) => ({
        path,
        href: agentHref(agent.name, "code", path),
        current: path === chosen,
        title: path,
        focus: `agentfile:${path}`,
      })), `agent:${agent.name}`),
      el("p", { class: "dim ftree-note", text: agent.kind === "default" ? "Shipped with the app." : "Shown as text. The platform never runs tools.py; only mfactory-cli does." })),
    el("div", { class: "panel flush code-panel file-pane" },
      el("div", { class: "code-bar" },
        el("span", { class: "mono", text: chosen }),
        el("div", { class: "code-bar-tools" }, md ? mdModeBar(modeKey, rerender) : null, el("span", { class: "dim mono", text: plural(lines, "line") }))),
      body));
}

function expectChips(expect: AgentDetail["cases"][number]["expect"]): HTMLElement[] {
  return [
    expect.outcome ? el("span", { class: "chip" }, "outcome ", el("span", { class: "mono", text: expect.outcome })) : null,
    expect.contains.length ? el("span", { class: "chip" }, "contains ", el("span", { class: "mono", text: expect.contains.join(", ") })) : null,
    expect.tools.length ? el("span", { class: "chip" }, "calls ", el("span", { class: "mono", text: expect.tools.join(", ") })) : null,
    expect.judge ? el("span", { class: "chip run", title: expect.judge, text: "judge" }) : null,
  ].filter((node) => node !== null);
}

function runsTable(runs: RunSummary[], agent: Agent): HTMLElement {
  return el("div", { class: "scroll" }, el("table", { class: "jobs" },
    el("thead", {}, el("tr", {}, ["Run", "Pass rate", "Model", "Duration", "When", "Version"].map((t) => el("th", { scope: "col", text: t })))),
    el("tbody", {}, runs.map((run) => el("tr", {},
      el("td", {}, el("a", { class: "mono plink", href: runHref(run.id), text: `#${run.id}` })),
      el("td", {}, rateBar(run)),
      el("td", {}, modelCell(run.model)),
      el("td", { class: "mono dim", text: seconds(run.seconds) }),
      el("td", { class: "dim", title: when(run.started_at), text: ago(run.started_at) }),
      el("td", {}, run.content_hash === agent.content_hash ? el("span", { class: "chip done", text: "this version" }) : el("span", { class: "chip off", text: "older" })))))));
}

function evalsTab(agent: AgentDetail): HTMLElement[] {
  const cases = agent.cases.length
    ? el("div", { class: "scroll" }, el("table", { class: "jobs" },
      el("thead", {}, el("tr", {}, ["Case", "Must show", "Input"].map((t) => el("th", { scope: "col", text: t })))),
      el("tbody", {}, agent.cases.map((c) => el("tr", {},
        el("td", { class: "mono", text: c.name }),
        el("td", {}, el("span", { class: "chips" }, expectChips(c.expect))),
        el("td", { class: "case-input wrap" }, el("details", {}, el("summary", { class: "dim", text: c.input.trim().split("\n")[0].slice(0, 90) }), el("pre", { class: "prompt", text: c.input.trim() }))))))))
    : el("div", { class: "empty" }, "No eval cases. Add ", el("code", { text: `agents/${agent.name}/evals/cases.yaml` }), ".");
  return [
    el("div", { class: "panel flush" }, el("div", { class: "panel-title" }, el("h3", { text: `Cases (${agent.cases.length})` }),
      el("span", { class: "dim", text: `passing at ${percent(agent.required_rate)}` })), cases),
    el("div", { class: "panel flush" }, el("div", { class: "panel-title" }, el("h3", { text: `Runs (${agent.runs.length})` }),
      el("span", { class: "dim", text: "Posted by mfactory-cli eval" })),
    agent.runs.length ? runsTable(agent.runs, agent) : el("div", { class: "empty" }, "No eval run yet. ", el("code", { text: `mfactory-cli eval ${agent.name}` }), " posts each run here.")),
  ];
}

function deploymentRow(d: Deployment & { eval: RunSummary | null }, agent: AgentDetail, latest: boolean): HTMLElement {
  const same = d.content_hash === agent.content_hash;
  return el("tr", {},
    el("td", {}, el("span", { class: "mono pname", text: `v${d.version}` }), latest ? el("span", { class: "chip done pchip", text: "live" }) : null),
    el("td", {}, el("span", { class: "mono", title: d.content_hash, text: shortHash(d.content_hash) }), same ? el("span", { class: "dim", text: "  matches the draft" }) : null),
    el("td", {}, d.eval ? resultCell(d.eval, false) : el("span", { class: "dim", text: d.eval_run_id ? `run #${d.eval_run_id}` : "no evals" })),
    el("td", { class: "dim", title: when(d.deployed_at), text: ago(d.deployed_at) }));
}

function deploymentsTab(agent: AgentDetail, appVersion: string): HTMLElement {
  if (agent.kind === "default") return el("div", { class: "panel" }, el("div", { class: "empty" }, `A default agent is not deployed: it ships with app ${versionLabel(appVersion)} and is always live.`));
  if (!agent.deployments.length) return el("div", { class: "panel" }, el("div", { class: "empty" }, "Not deployed yet. ", el("code", { text: `mfactory-cli agents deploy ${agent.name}` }), " or the Deploy button puts a version into the system."));
  return el("div", { class: "panel flush" }, el("div", { class: "scroll" }, el("table", { class: "jobs" },
    el("thead", {}, el("tr", {}, ["Version", "Content hash", "Eval result", "Deployed"].map((t) => el("th", { scope: "col", text: t })))),
    el("tbody", {}, agent.deployments.map((d, i) => deploymentRow(d, agent, i === 0))))));
}

function agentPage(route: Extract<AgentRoute, { kind: "agent" }>, listing: Slot<Listing>, options: Options): HTMLElement[] {
  const crumbs = el("div", { class: "crumbs" }, el("a", { href: "#/agents", text: "Agents" }), " / ", el("span", { class: "mono", text: route.name }));
  if (listing.state === "loading") return [crumbs, el("p", { class: "dim", text: "Loading…" })];
  if (listing.state === "failed") return [crumbs, el("p", { class: "error", text: `Could not load agents: ${listing.message}` })];
  if (!listing.data.agents.some((a) => a.name === route.name)) {
    const problems = listing.data.problems.filter((p) => p.agent === route.name);
    return [crumbs, ...(problems.length ? brokenPage(route.name, problems) : [notice(`No agent is named "${route.name}".`)])];
  }
  const slot = data.detail(route.name);
  if (slot.state === "loading") return [crumbs, el("p", { class: "dim", text: "Loading…" })];
  if (slot.state === "failed") return [crumbs, notice(`Could not load ${route.name}: ${slot.message}`)];
  const agent = slot.data;
  const appVersion = listing.data.app_version;
  const tab = (id: Tab, label: string, count: number | null): HTMLElement => {
    const on = route.tab === id;
    return el("button", {
      type: "button", role: "tab", "aria-selected": String(on), "aria-pressed": String(on), "data-focus": `agenttab:${id}`,
      onclick: () => {
        location.hash = agentHref(route.name, id);
      },
    }, label, count === null ? null : el("span", { class: "tab-count", text: String(count) }));
  };
  const remote = agent.a2a !== null; // it has no prompt and no evals here
  const body = remote && (route.tab === "prompt" || route.tab === "evals") ? [notice("This agent runs elsewhere, so its prompt and its evals are not here.")]
    : route.tab === "prompt" ? promptTab(agent, options.rerender)
    : route.tab === "code" ? [codeTab(agent, route, options.rerender)]
      : route.tab === "evals" ? evalsTab(agent)
        : route.tab === "deployments" ? [deploymentsTab(agent, appVersion)]
          : [...overviewTab(agent, appVersion), cardPanel(agent), policiesPanel(agent.name)].filter((node) => node !== null);
  return [
    crumbs,
    el("div", { class: "head agent-head" },
      el("div", {}, el("div", { class: "pipe-title" }, el("h1", { class: "mono", text: agent.name }), kindChip(agent), statusPill(agent)),
        el("p", { class: "sub", text: agent.description || "No description." })),
      deployBox(agent)),
    deployNotice(agent.name),
    agent.store_error ? el("p", { class: "stale", text: `The platform database is not available: ${agent.store_error}` }) : null,
    el("div", { class: "tabs jobtabs", role: "tablist", "aria-label": "Agent" },
      tab("overview", "Overview", null), remote ? null : tab("prompt", "Prompt", null), tab("code", "Code", null),
      remote ? null : tab("evals", "Evals", agent.runs.length), tab("deployments", "Deployments", agent.kind === "default" ? null : agent.deployments.length)),
    el("div", { class: "agent-body", role: "tabpanel" }, ...body),
  ].filter((node) => node !== null);
}

/** The Agents pages for the route: the table, or one agent. */
export function agentsView(route: AgentRoute, options: Options): HTMLElement[] {
  data.beginDraw(options.rerender);
  const listing = data.listing();
  return route.kind === "list" ? listView(listing, options) : agentPage(route, listing, options);
}
