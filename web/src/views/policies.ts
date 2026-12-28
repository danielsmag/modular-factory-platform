// Policies: a table of the home's policies/, what each permits and forbids and what it is attached to. Read-only, as
// the files are edited in the home.
//
// Route: #/policies.
import { el } from "../lib/dom";
import { plural } from "../lib/format";
import { tableBox } from "../lib/table-box";
import * as data from "./agent-data";
import type { Policy, PolicyEntry } from "./agent-data";

/** What a policy is attached to, one line for each key it names. */
function attached(p: Policy): string[] {
  const lines = [
    p.agents ? `agents: ${p.agents.join(", ")}` : "",
    p.except.length ? `not agents: ${p.except.join(", ")}` : "",
    p.teams ? `teams: ${p.teams.join(", ")}` : "",
    p.pipes ? `pipes: ${p.pipes.join(", ")}` : "",
    p.projects ? `projects: ${p.projects.join(", ")}` : "",
  ].filter((line) => line);
  return lines.length ? lines : ["every run"];
}

function entryText(e: PolicyEntry): string {
  return e.tools.join(", ") + (e.writing ? " (those that write)" : "") + (e.except.length ? `, but not ${e.except.join(", ")}` : "");
}

function rules(p: Policy): HTMLElement[] {
  const line = (verb: string, e: PolicyEntry): HTMLElement =>
    el("div", { class: "wrap" }, el("span", { class: "dim", text: `${verb} ` }), el("span", { class: "mono", text: entryText(e) }));
  return [...p.permit.map((e) => line("permit", e)), ...p.forbid.map((e) => line("forbid", e))];
}

function mode(p: Policy, all: "enforce" | "log"): string {
  if (!p.enabled) return "Off";
  return p.mode === "log" || all === "log" ? "Log only" : "Enforce";
}

export function policiesView(redraw: () => void): HTMLElement[] {
  data.beginDraw(redraw);
  const slot = data.policies();
  const head = el("div", { class: "head" },
    el("div", {}, el("h1", { text: "Policies" }),
      el("p", { class: "sub" }, "Which tools agents may call, from ", el("code", { text: "policies/" }), " of this home. A call goes through when a policy that applies permits it and none forbids it.")));
  if (slot.state === "loading") return [head, el("p", { class: "dim", text: "Loading…" })];
  if (slot.state === "failed") return [head, el("p", { class: "error", text: `Could not load policies: ${slot.message}` })];
  const found = slot.data;
  if (!found.folder) return [head, el("div", { class: "notice" }, "This home has no ", el("code", { text: "policies/" }), " folder, so no tool call is checked.")];
  return [
    head,
    found.mode === "log"
      ? el("div", { class: "notice", style: "margin-bottom:12px" }, "Nothing is refused: ", el("code", { text: "platform.toml" }), " has ", el("code", { text: "[policies] mode = \"log\"" }), ". A run's trace says what would have been.")
      : null,
    found.problems.length
      ? el("div", { class: "panel proj-problems" }, el("h3", { text: `${plural(found.problems.length, "problem")} in policies/` }),
        el("ul", { class: "problems" }, found.problems.map((p) => el("li", { class: "mono wrap", text: p }))))
      : null,
    tableBox<Policy>({
      id: "policies", title: "Policies", items: found.policies, rerender: redraw, paged: true, empty: "No policies: every tool call is refused.",
      text: (p) => `${p.name} ${p.description} ${attached(p).join(" ")} ${[...p.permit, ...p.forbid].map(entryText).join(" ")}`,
      picks: [{ key: "mode", label: "Mode", all: "Any mode", values: (p) => [mode(p, found.mode)] }],
      table: (shown) => el("div", { class: "scroll" }, el("table", { class: "jobs" },
        el("thead", {}, el("tr", {}, ["Name", "Attached to", "Mode", "Permits and forbids", "Agents"].map((t) => el("th", { scope: "col", text: t })))),
        el("tbody", {}, shown.map((p) => el("tr", {},
          el("td", { class: "wrap" }, el("span", { class: "mono pname", text: p.name }), el("div", { class: "dim", text: p.description || "No description" })),
          el("td", { class: "wrap" }, attached(p).map((line) => el("div", { class: "mono", text: line })),
            p.pipes_only ? el("div", { class: "dim", title: "A project names its own pipes, so renaming one leaves this policy behind.", text: "by pipe name only" }) : null),
          el("td", { text: mode(p, found.mode) }),
          el("td", { class: "wrap" }, rules(p)),
          el("td", { class: "mono", text: String(p.matches) })))))),
    }),
  ].filter((node) => node !== null);
}
