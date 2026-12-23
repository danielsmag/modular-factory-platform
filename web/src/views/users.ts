// Settings, Users: the organization's admin adds people, changes their role, disables them and resets passwords.
import { el } from "../lib/dom";
import { tableBox } from "../lib/table-box";
import { input } from "./connections";
import { Loaded, PROVIDERS, check, formPanel, type Person } from "./people-common";

type Form = {
  /** The user being edited, or null for a new one. */
  username: string | null;
  name: string;
  login: string;
  password: string;
  org_admin: boolean;
  active: boolean;
  accounts: Record<string, string>;
};

export const users = new Loaded<{ users: Person[] }>("/users");
let form: Form | null = null;

function open(person: Person | null): void {
  form = {
    username: person?.username ?? null,
    login: person?.username ?? "",
    name: person?.name ?? "",
    password: "",
    org_admin: person?.org_admin ?? false,
    active: person?.active ?? true,
    accounts: { ...person?.accounts },
  };
  users.notice = "";
  users.redraw();
}

function close(): void {
  form = null;
  users.redraw();
}

async function save(): Promise<void> {
  const f = form;
  if (!f) return;
  const made = f.username === null
    ? await users.change(`Added ${f.login}.`, "POST", "/users", { username: f.login, name: f.name, password: f.password, org_admin: f.org_admin })
    : await users.change(`Saved ${f.username}.`, "PATCH", "/users/" + encodeURIComponent(f.username), {
        name: f.name,
        org_admin: f.org_admin,
        active: f.active,
        password: f.password || null,
        // Every provider is sent, so a field left empty unlinks the account.
        accounts: Object.fromEntries(PROVIDERS.map((p) => [p.key, f.accounts[p.key] ?? ""])),
      });
  if (made) {
    form = null;
    users.redraw();
  }
}

function formView(f: Form): HTMLElement {
  const adding = f.username === null;
  return formPanel(adding ? "Add a user" : `Edit ${f.username}`, [
    input("Username", f.login, (v) => { f.login = v; }, { disabled: !adding, required: true }),
    input("Name", f.name, (v) => { f.name = v; }),
    input(adding ? "Password" : "New password", f.password, (v) => { f.password = v; }, {
      type: "password", required: adding, help: adding ? "At least 8 characters" : "Left empty, it stays. A new one signs the user out.",
    }),
    adding ? null : PROVIDERS.map((p) => input(p.label, f.accounts[p.key] ?? "", (v) => { f.accounts[p.key] = v; }, { help: p.help })),
    el("div", { class: "conn-field" },
      check("Organization admin", f.org_admin, (on) => { f.org_admin = on; }),
      adding ? null : check("Can sign in", f.active, (on) => { f.active = on; })),
  ].flat(), () => void save(), close);
}

function table(people: Person[]): HTMLElement {
  return tableBox<Person>({
    id: "users", title: "Users", items: people, rerender: users.redraw, paged: true, empty: "No users.",
    text: (p) => `${p.username} ${p.name} ${Object.values(p.accounts).join(" ")}`,
    picks: [
      { key: "team", label: "Team", all: "Any team", values: (p) => Object.keys(p.teams) },
      { key: "role", label: "Role", all: "Any role", values: (p) => [p.org_admin ? "organization admin" : "user"] },
      { key: "status", label: "Status", all: "Any status", values: (p) => [p.active ? "active" : "disabled"] },
    ],
    table: (shown) => el("div", { class: "scroll" }, el("table", { class: "conn-table" },
      el("thead", {}, el("tr", {}, ["Username", "Name", "Role", "Teams", "Accounts", "Status", ""].map((t) => el("th", { scope: "col", text: t })))),
      el("tbody", {}, shown.map((p) => el("tr", {},
        el("td", { class: "mono", text: p.username }),
        el("td", { text: p.name }),
        el("td", { text: p.org_admin ? "Organization admin" : "User" }),
        el("td", { class: "mono", text: Object.entries(p.teams).map(([slug, admin]) => (admin ? `${slug} (admin)` : slug)).join(", ") }),
        el("td", { class: "mono", text: Object.entries(p.accounts).map(([k, v]) => `${k}: ${v}`).join(", ") }),
        el("td", { text: p.active ? "Active" : "Disabled" }),
        el("td", { class: "conn-row-actions" }, el("button", { type: "button", class: "btn", onclick: () => open(p), text: "Edit" }))))))),
  });
}

export function usersView(redraw: () => void): HTMLElement[] {
  users.ensure(redraw);
  const add = users.data && !form ? el("button", { type: "button", class: "btn primary", onclick: () => open(null), text: "Add user" }) : null;
  return users.page("Users", "Who can sign in, and the accounts that are theirs.", add,
    (data) => [form ? formView(form) : null, table(data.users)]);
}

export function resetUsers(): void {
  form = null;
  users.reset();
}
