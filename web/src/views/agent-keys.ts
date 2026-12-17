// Settings → Agents: the connection each agent's model key comes from, and whether it is there.
//
// An agent names its connection in agent.yaml (`key: <id>`); without one it uses `<provider>_default`, and without
// that the provider's variable in the worker's environment. The API gives the id (`key_connection`) and the variable
// (`key_env`); this page checks the id against the connections. It changes nothing: Create opens Connections.
import { codeView } from "../lib/code";
import { el } from "../lib/dom";
import { createSlots } from "../lib/slots";
import type { Slot } from "../lib/slots";
import type { Agent, Listing } from "./agent-data";
import { modelCell } from "./agents";
import { startAddConnection } from "./connections";

type Conn = { conn_id: string; conn_type: string; values: Record<string, string>; store: string };
type Connections = { configured: boolean; error: string | null; connections: Conn[] };
type State = { cls: string; text: string; hint: string; create: boolean };

const slots = createSlots();
/** Ask again for the agents and the connections: the dashboard calls it every few seconds while the tab is open. */
export const refresh = slots.refresh;

const USE_IN_CODE = `from mfactory.sdk import Connection


def lookup_ticket(ticket_id: str) -> str:
    """Read a ticket from Jira."""
    jira = Connection.get("jira_default")  # any connection in Settings → Connections
    token = jira.value("token")
    ...`;

function provider(agent: Agent): string {
  return agent.model.split(":")[0];
}

/** Why the connection cannot give this model its key, as the worker would say; "" when it can. */
function mismatch(conn: Conn, wanted: string): string {
  if (conn.conn_type === "anthropic") return wanted === "anthropic" ? "" : `it is for Anthropic, but the model is from ${wanted}`;
  if (conn.conn_type === "llm") return conn.values.provider === wanted ? "" : `it is for ${conn.values.provider}, but the model is from ${wanted}`;
  return `it is a ${conn.conn_type} connection, and a model key is an llm or anthropic one`;
}

function stateOf(agent: Agent, found: Conn | undefined): State {
  if (found) {
    const wrong = mismatch(found, provider(agent));
    return wrong
      ? { cls: "st-failed", text: "Wrong type", hint: `Runs fail: ${wrong}.`, create: false }
      : { cls: "st-success", text: "Found", hint: `In the ${found.store} store.`, create: false };
  }
  if (agent.key) return { cls: "st-failed", text: "Missing", hint: "agent.yaml names this connection, so runs fail until it exists.", create: true };
  if (agent.key_env) return { cls: "st-retry", text: `Uses ${agent.key_env}`, hint: `No such connection: the worker uses ${agent.key_env} from its environment, and runs fail without it.`, create: true };
  return { cls: "st-none", text: "None needed", hint: "This provider needs no key.", create: false };
}

function create(agent: Agent): void {
  const wanted = provider(agent);
  if (wanted === "anthropic") startAddConnection(agent.key_connection, "anthropic");
  else startAddConnection(agent.key_connection, "llm", { provider: wanted });
}

function row(agent: Agent, conns: Map<string, Conn>): HTMLElement {
  const found = conns.get(agent.key_connection);
  const s = stateOf(agent, found);
  return el("tr", {},
    el("td", {}, el("a", { class: "mono pname", href: `#/agents/${encodeURIComponent(agent.name)}`, text: agent.name })),
    el("td", {}, modelCell(agent.model)),
    el("td", { class: "mono", text: agent.key_connection }),
    el("td", { class: "dim" }, agent.key ? ["agent.yaml ", el("code", { text: "key:" })] : `default for ${provider(agent)}`),
    el("td", {},
      el("span", { class: `pill ${s.cls}`, title: s.hint }, el("i", { class: "dot" }), s.text),
      found ? el("span", { class: "src", text: ` ${found.store}` }) : null),
    el("td", { class: "key-action" },
      s.create ? el("button", { type: "button", class: "btn", "data-focus": `keycreate:${agent.name}`, onclick: () => create(agent), text: "Create" }) : null));
}

/** The Agents tab of Settings. ``redraw`` redraws the page when what it asked for arrives. */
export function agentKeysView(redraw: () => void): HTMLElement[] {
  slots.beginDraw(redraw);
  const agents: Slot<Listing> = slots.ask<Listing>("agents", "/api/v1/agents");
  const connections: Slot<Connections> = slots.ask<Connections>("connections", "/api/v1/connections");
  const head = el("div", { class: "head" },
    el("div", {}, el("h2", { text: "Agents" }),
      el("p", { class: "sub" }, "The connection each agent's model key comes from. An agent names one in its ",
        el("code", { text: "agent.yaml" }), " with ", el("code", { text: "key: <id>" }), "; without one it uses ",
        el("code", { text: "<provider>_default" }), ".")),
    el("a", { class: "btn", href: "#/config/connections", text: "Connections" }));
  const body: (HTMLElement | null)[] = [];
  if (agents.state === "loading" || connections.state === "loading") body.push(el("p", { class: "dim", text: "Loading…" }));
  else if (agents.state === "failed") body.push(el("p", { class: "error", text: `Could not load agents: ${agents.message}` }));
  else {
    const listed = connections.state === "ready" && connections.data.configured ? connections.data.connections : [];
    if (connections.state === "failed") body.push(el("p", { class: "error", text: `Could not load connections: ${connections.message}` }));
    else if (!connections.data.configured) body.push(el("p", { class: "error", text: connections.data.error ?? "Connections are not set up: see the Connections tab." }));
    const conns = new Map(listed.map((c) => [c.conn_id, c]));
    // The home's own agents first, as on the Agents page.
    const sorted = [...agents.data.agents].sort((a, b) => Number(a.kind === "default") - Number(b.kind === "default") || a.name.localeCompare(b.name));
    body.push(sorted.length
      ? el("div", { class: "scroll" }, el("table", { class: "jobs agents-table" },
        el("thead", {}, el("tr", {}, ["Agent", "Model", "Connection", "From", "State", ""].map((t) => el("th", { scope: "col", text: t })))),
        el("tbody", {}, sorted.map((agent) => row(agent, conns)))))
      : el("div", { class: "empty", text: "No agents." }));
  }
  return [
    el("div", { class: "panel conn" }, head, body),
    el("div", { class: "panel start-here" },
      el("h3", { text: "Use a connection in your code" }),
      el("p", { class: "sub" }, "An agent's ", el("code", { text: "tools.py" }), " reads any connection by id. In a job it comes from here; with ",
        el("code", { text: "mfactory-cli eval" }), " or in your own tests, from ", el("code", { text: "MFACTORY_CONN_<ID>" }), " as JSON."),
      codeView(USE_IN_CODE)),
  ];
}
