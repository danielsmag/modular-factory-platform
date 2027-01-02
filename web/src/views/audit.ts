// Settings, Audit log: who changed users, teams, desks, tokens and connections. The organization's admin reads it, and
// nobody changes it. The API gives the newest rows, and "Load older" the ones before them.
import { el } from "../lib/dom";
import { stamp } from "../lib/format";
import { tableBox } from "../lib/table-box";
import { Loaded, call, messageOf } from "./people-common";

/** In `detail`, a value that was another before is `{from, to}`. */
type Entry = { id: number; at: string; username: string; via: "page" | "mcp"; action: string; target: string; detail: Record<string, unknown> };
type Listing = { entries: Entry[]; older: boolean };

const audit = new Loaded<Listing>("/audit");
let loadingOlder = false;

const shown = (value: unknown): string =>
  Array.isArray(value) ? value.join(", ") || "none" : value === "" ? "none" : String(value);

/** "org_admin: false → true", a part for each value. */
function detailText(detail: Record<string, unknown>): string {
  return Object.entries(detail).map(([key, value]) => {
    const change = value !== null && typeof value === "object" && !Array.isArray(value) ? value as { from: unknown; to: unknown } : null;
    return `${key}: ${change ? `${shown(change.from)} → ${shown(change.to)}` : shown(value)}`;
  }).join(" · ");
}

async function loadOlder(): Promise<void> {
  const have = audit.data;
  if (!have || loadingOlder) return;
  loadingOlder = true;
  audit.redraw();
  try {
    const next = (await call("GET", `/audit?before=${have.entries[have.entries.length - 1].id}`)) as Listing;
    // The reader may have left the page, or come back to a new list, while it loaded.
    if (audit.data === have) audit.data = { entries: [...have.entries, ...next.entries], older: next.older };
    audit.error = "";
  } catch (error) {
    audit.error = messageOf(error);
  } finally {
    loadingOlder = false;
    audit.redraw();
  }
}

function table(entries: Entry[]): HTMLElement {
  return tableBox<Entry>({
    id: "audit", title: "Changes", items: entries, rerender: audit.redraw, paged: true, empty: "Nothing was changed yet.",
    text: (e) => `${e.username} ${e.action} ${e.target} ${detailText(e.detail)}`,
    picks: [
      { key: "who", label: "Who", all: "Anyone", values: (e) => (e.username ? [e.username] : []) },
      { key: "action", label: "Action", all: "Any action", values: (e) => [e.action] },
    ],
    table: (rows) => el("div", { class: "scroll" }, el("table", { class: "conn-table" },
      el("thead", {}, el("tr", {}, ["When", "Who", "Through", "Action", "On", "Details"].map((t) => el("th", { scope: "col", text: t })))),
      el("tbody", {}, rows.map((e) => el("tr", {},
        el("td", { text: stamp(e.at) }),
        el("td", { class: e.username ? "mono" : "dim", text: e.username || "Sign-in off" }),
        el("td", { text: e.via }),
        el("td", { class: "mono", text: e.action }),
        el("td", { class: "mono", text: e.target }),
        el("td", { text: detailText(e.detail) })))))),
  });
}

export function auditView(redraw: () => void): HTMLElement[] {
  audit.ensure(redraw);
  return audit.page("Audit log", "Who changed users, teams, job desks, API tokens and connections. Changes to jobs are not listed here.", null, (data) => [
    table(data.entries),
    data.older ? el("p", { class: "tbox-note" },
      el("button", { type: "button", class: "btn", disabled: loadingOlder, onclick: () => void loadOlder(), text: loadingOlder ? "Loading…" : "Load older" }),
      el("span", { class: "dim", text: ` The search looks in the ${data.entries.length} newest changes.` })) : null,
  ]);
}

export function resetAudit(): void {
  audit.reset();
}
