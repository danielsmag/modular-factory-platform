// Settings → Connections: list, add, edit, delete and test connections, as Airflow's Admin → Connections.
//
// Secret values never reach the page: the API masks them as ***. An edit leaves a secret field empty
// to keep it, and the page sends *** for it, which the API reads as "unchanged".
import { WRITE_HEADERS } from "../lib/api";
import { el } from "../lib/dom";

const API = "/api/v1/connections";
const MASK = "***";

type Field = { name: string; label: string; secret: boolean; required: boolean; default: string; help: string; multiline: boolean };
type ConnType = { conn_type: string; label: string; fields: Field[] };
type Conn = { conn_id: string; conn_type: string; description: string; values: Record<string, string>; store: string };
type Store = { kind: string; label: string; writable: boolean };
type Listing = {
  configured: boolean;
  error: string | null;
  connections: Conn[];
  stores: Store[];
  default: string | null;
  types: ConnType[];
};
type Form = {
  mode: "add" | "edit";
  conn_id: string;
  conn_type: string;
  description: string;
  store: string;
  values: Record<string, string>;
  error: string;
  saving: boolean;
};
type Tested = { state: "testing" } | { state: "done"; ok: boolean; message: string };

const state: {
  listing: Listing | null;
  loading: boolean;
  loadError: string;
  form: Form | null;
  choosing: boolean;
  tested: Record<string, Tested>;
  notice: string;
} = { listing: null, loading: false, loadError: "", form: null, choosing: false, tested: {}, notice: "" };

let rerender: () => void = () => {};

/** True while a form is open, so the page's refresh does not redraw it under the cursor. */
export function isEditingConnection(): boolean {
  return state.form !== null || state.choosing;
}

async function call(method: string, path: string, body?: unknown): Promise<unknown> {
  const res = await fetch(API + path, {
    method,
    cache: "no-store",
    headers: method === "GET" ? {} : WRITE_HEADERS,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (res.status === 204) return null;
  const data: unknown = await res.json().catch(() => null);
  if (!res.ok) {
    const detail = data && typeof data === "object" && "detail" in data ? (data as { detail: unknown }).detail : null;
    throw new Error(typeof detail === "string" ? detail : `${method} ${API}${path} answered ${res.status}`);
  }
  return data;
}

async function load(): Promise<void> {
  state.loading = true;
  try {
    state.listing = (await call("GET", "")) as Listing;
    state.loadError = "";
  } catch (error) {
    state.loadError = error instanceof Error ? error.message : String(error);
  } finally {
    state.loading = false;
    rerender();
  }
}

function typeOf(conn_type: string): ConnType | undefined {
  return state.listing?.types.find((t) => t.conn_type === conn_type);
}

function writableStores(): Store[] {
  return (state.listing?.stores ?? []).filter((s) => s.writable);
}

/** An add form for ``conn_type``. False when the API does not know the type. */
function addForm(conn_type: string): boolean {
  const kind = typeOf(conn_type);
  if (!kind) return false;
  state.form = {
    mode: "add",
    conn_id: "",
    conn_type: kind.conn_type,
    description: "",
    store: state.listing?.default ?? writableStores()[0]?.kind ?? "",
    values: Object.fromEntries(kind.fields.map((f) => [f.name, f.default])),
    error: "",
    saving: false,
  };
  state.choosing = false;
  state.notice = "";
  return true;
}

/** Add connection first asks which type to create, as Airflow's connection type list does. */
function openChoose(): void {
  state.choosing = true;
  state.notice = "";
  rerender();
}

function chooseView(types: ConnType[]): HTMLElement {
  return el("div", { class: "panel conn-form" },
    el("div", { class: "head" }, el("h3", { text: "Choose a connection type" })),
    el("div", { class: "conn-types" }, types.map((t) => el("button", {
      type: "button", class: "conn-type", onclick: () => { if (addForm(t.conn_type)) rerender(); },
    }, el("strong", { text: t.label }), el("span", { class: "dim mono", text: t.conn_type })))),
    el("div", { class: "conn-actions" },
      el("button", { type: "button", class: "btn", onclick: () => { state.choosing = false; rerender(); }, text: "Cancel" })));
}

function openEdit(conn: Conn): void {
  state.form = {
    mode: "edit",
    conn_id: conn.conn_id,
    conn_type: conn.conn_type,
    description: conn.description,
    store: conn.store,
    // A secret starts empty: left empty, it keeps the stored value.
    values: Object.fromEntries(Object.entries(conn.values).map(([k, v]) => [k, v === MASK ? "" : v])),
    error: "",
    saving: false,
  };
  state.notice = "";
  rerender();
}

async function save(): Promise<void> {
  const form = state.form;
  if (!form) return;
  const kind = typeOf(form.conn_type);
  const values: Record<string, string> = {};
  for (const field of kind?.fields ?? []) {
    const value = form.values[field.name] ?? "";
    values[field.name] = form.mode === "edit" && field.secret && value === "" ? MASK : value;
  }
  form.saving = true;
  form.error = "";
  rerender();
  try {
    if (form.mode === "add") {
      await call("POST", "", { conn_id: form.conn_id.trim(), conn_type: form.conn_type, description: form.description, values, store: form.store });
    } else {
      await call("PUT", "/" + encodeURIComponent(form.conn_id), { description: form.description, values });
    }
    state.notice = `Saved ${form.conn_id.trim()} in ${form.store}.`;
    state.form = null;
    await load();
  } catch (error) {
    form.saving = false;
    form.error = error instanceof Error ? error.message : String(error);
    rerender();
  }
}

async function remove(conn: Conn): Promise<void> {
  if (!window.confirm(`Delete the connection ${conn.conn_id} from ${conn.store}?`)) return;
  try {
    await call("DELETE", "/" + encodeURIComponent(conn.conn_id) + "?store=" + encodeURIComponent(conn.store));
    state.notice = `Deleted ${conn.conn_id} from ${conn.store}.`;
  } catch (error) {
    state.notice = error instanceof Error ? error.message : String(error);
  }
  await load();
}

async function test(conn: Conn): Promise<void> {
  state.tested[conn.conn_id] = { state: "testing" };
  rerender();
  try {
    const result = (await call("POST", "/" + encodeURIComponent(conn.conn_id) + "/test")) as { ok: boolean; message: string };
    state.tested[conn.conn_id] = { state: "done", ok: result.ok, message: result.message };
  } catch (error) {
    state.tested[conn.conn_id] = { state: "done", ok: false, message: error instanceof Error ? error.message : String(error) };
  }
  rerender();
}

function input(label: string, value: string, onInput: (v: string) => void, opts: { type?: string; placeholder?: string; disabled?: boolean; help?: string; required?: boolean; multiline?: boolean } = {}): HTMLElement {
  const common = {
    placeholder: opts.placeholder ?? "",
    disabled: opts.disabled ?? false,
    autocomplete: "off",
    spellcheck: "false",
    oninput: (e: Event) => onInput((e.target as HTMLInputElement | HTMLTextAreaElement).value),
  };
  return el("label", { class: opts.multiline ? "conn-field conn-wide" : "conn-field" },
    el("span", { class: "conn-label" }, label, opts.required ? el("span", { class: "conn-req", text: " *" }) : null),
    opts.multiline
      ? el("textarea", { ...common, text: value, rows: 4, class: opts.type === "password" ? "conn-secret" : "" })
      : el("input", { ...common, value, type: opts.type ?? "text" }),
    opts.help ? el("span", { class: "conn-help dim", text: opts.help }) : null);
}

function select(label: string, value: string, options: { value: string; text: string }[], onChange: (v: string) => void, disabled = false): HTMLElement {
  return el("label", { class: "conn-field" },
    el("span", { class: "conn-label", text: label }),
    el("select", { disabled, onchange: (e: Event) => onChange((e.target as HTMLSelectElement).value) },
      options.map((o) => el("option", { value: o.value, selected: o.value === value, text: o.text }))));
}

function formView(form: Form): HTMLElement {
  const listing = state.listing as Listing;
  const kind = typeOf(form.conn_type);
  const editing = form.mode === "edit";
  return el("div", { class: "panel conn-form" },
    el("div", { class: "head" }, el("h3", { text: editing ? `Edit ${form.conn_id}` : "Add a connection" })),
    el("div", { class: "conn-grid" },
      input("Connection id", form.conn_id, (v) => { form.conn_id = v; }, { disabled: editing, placeholder: "github_default", required: true, help: "Lowercase letters, digits, _ and -" }),
      select("Type", form.conn_type, listing.types.map((t) => ({ value: t.conn_type, text: t.label })), (v) => {
        form.conn_type = v;
        form.values = Object.fromEntries((typeOf(v)?.fields ?? []).map((f) => [f.name, f.default]));
        rerender();
      }, editing),
      select("Store", form.store, (editing ? listing.stores : writableStores()).map((s) => ({ value: s.kind, text: s.label })), (v) => { form.store = v; }, editing),
      input("Description", form.description, (v) => { form.description = v; }),
      (kind?.fields ?? []).map((f) => input(f.label, form.values[f.name] ?? "", (v) => { form.values[f.name] = v; }, {
        type: f.secret ? "password" : "text",
        multiline: f.multiline,
        placeholder: f.secret && editing ? "unchanged: type to replace" : f.default,
        help: f.help,
        required: f.required,
      }))),
    form.error ? el("p", { class: "error", role: "alert", text: form.error }) : null,
    el("div", { class: "conn-actions" },
      el("button", { type: "button", class: "btn primary", disabled: form.saving, onclick: () => void save(), text: form.saving ? "Saving…" : "Save" }),
      el("button", { type: "button", class: "btn", onclick: () => { state.form = null; rerender(); }, text: "Cancel" })));
}

function testLine(conn: Conn): HTMLElement | null {
  const tested = state.tested[conn.conn_id];
  if (!tested) return null;
  if (tested.state === "testing") return el("span", { class: "dim", text: "testing…" });
  return el("span", { class: tested.ok ? "good" : "error conn-inline", text: (tested.ok ? "ok: " : "failed: ") + tested.message });
}

function table(listing: Listing): HTMLElement {
  if (!listing.connections.length) return el("div", { class: "empty", text: "No connections yet." });
  const writable = new Set(listing.stores.filter((s) => s.writable).map((s) => s.kind));
  const label = (t: string) => typeOf(t)?.label ?? t;
  return el("div", { class: "scroll" }, el("table", { class: "conn-table" },
    el("thead", {}, el("tr", {}, ["Id", "Type", "Store", "Description", ""].map((t) => el("th", { scope: "col", text: t })))),
    el("tbody", {}, listing.connections.map((conn) => el("tr", {},
      el("td", { class: "mono", text: conn.conn_id }),
      el("td", { text: label(conn.conn_type) }),
      el("td", {}, el("span", { class: "src", text: conn.store })),
      el("td", { class: "wrap" }, conn.description, el("div", {}, testLine(conn))),
      el("td", { class: "conn-row-actions" },
        el("button", { type: "button", class: "btn", onclick: () => void test(conn), text: "Test" }),
        writable.has(conn.store) ? el("button", { type: "button", class: "btn", onclick: () => openEdit(conn), text: "Edit" }) : null,
        writable.has(conn.store) ? el("button", { type: "button", class: "btn danger", onclick: () => void remove(conn), text: "Delete" }) : null))))));
}

/** The Connections tab. ``redraw`` redraws the page; the view calls it after each load or change. */
export function connectionsView(redraw: () => void): HTMLElement[] {
  rerender = redraw;
  if (!state.listing && !state.loading && !state.loadError) void load();
  const listing = state.listing;
  const canAdd = !!listing?.configured && writableStores().length > 0 && !state.form && !state.choosing && listing.types.length > 0;
  const head = el("div", { class: "head" },
    el("div", {}, el("h2", { text: "Connections" }),
      el("p", { class: "sub", text: "Credentials the platform uses. Secret values are never shown here." })),
    canAdd ? el("button", { type: "button", class: "btn primary", onclick: openChoose, text: "Add connection" }) : null);
  const body: (HTMLElement | null)[] = [];
  if (state.loadError) body.push(el("p", { class: "error", text: `Could not load connections: ${state.loadError}` }));
  else if (!listing) body.push(el("p", { class: "dim", text: "Loading…" }));
  else if (!listing.configured) {
    body.push(el("div", { class: "notice" },
      el("p", { text: listing.error ?? "Connections are not set up." }),
      el("p", {}, "They need a home repository (", el("code", { text: "MFACTORY_HOME" }), "). The postgres store also needs ",
        el("code", { text: "MFACTORY_DATABASE_URL" }), " and ", el("code", { text: "MFACTORY_FERNET_KEY" }),
        " (make one with ", el("code", { text: "openssl rand -base64 32 | tr '+/' '-_'" }), ").")));
  } else {
    if (listing.error) body.push(el("p", { class: "error", text: listing.error }));
    if (state.notice) body.push(el("p", { class: "good", role: "status", text: state.notice }));
    if (state.choosing) body.push(chooseView(listing.types));
    if (state.form) body.push(formView(state.form));
    body.push(table(listing));
    body.push(el("p", { class: "sub" }, "Looked up in this order, the first store with the id wins: ",
      listing.stores.map((s, i) => [i ? " → " : "", el("span", { class: "src", text: s.kind })]), "."));
  }
  return [el("div", { class: "panel conn" }, head, body)];
}
