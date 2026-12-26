// Settings, Account: a user's own name, tracker accounts and password.
import { el } from "../lib/dom";
import { tableBox } from "../lib/table-box";
import { input } from "./connections";
import { Loaded, PROVIDERS, call, formPanel, messageOf, type Person } from "./people-common";

type Token = { id: number; name: string; created_at: string; last_used_at: string | null };

export const account = new Loaded<Person>("/account");
const tokens = new Loaded<{ tokens: Token[] }>("/account/tokens");
let tokenName = "";
/** The secret of the token just made. The API gives it once. */
let made: { name: string; token: string } | null = null;
let profile: { name: string; accounts: Record<string, string> } | null = null;
let passwords = { current: "", new: "" };

async function saveProfile(): Promise<void> {
  if (!profile) return;
  const accounts = Object.fromEntries(PROVIDERS.map((p) => [p.key, profile?.accounts[p.key] ?? ""]));
  if (await account.change("Saved.", "PUT", "/account", { name: profile.name, accounts })) {
    profile = null;
    account.redraw();
  }
}

async function savePassword(): Promise<void> {
  if (await account.change("Password changed. Other sign-ins of yours have ended.", "POST", "/account/password", passwords)) {
    passwords = { current: "", new: "" };
    account.redraw();
  }
}

async function createToken(): Promise<void> {
  try {
    made = (await call("POST", "/account/tokens", { name: tokenName })) as { name: string; token: string };
    tokenName = "";
    tokens.error = "";
    tokens.notice = "";
    await tokens.load();
  } catch (error) {
    tokens.error = messageOf(error);
    tokens.redraw();
  }
}

async function removeToken(token: Token): Promise<void> {
  if (!window.confirm(`Remove the token ${token.name}? What uses it stops working.`)) return;
  made = null;
  await tokens.change(`Removed ${token.name}.`, "DELETE", `/account/tokens/${token.id}`);
}

const day = (at: string): string => new Date(at).toLocaleString();

function tokenTable(all: Token[]): HTMLElement {
  return tableBox<Token>({
    id: "tokens", title: "API tokens", items: all, rerender: tokens.redraw, paged: true,
    empty: "No tokens. A script or an MCP client needs one.", text: (t) => t.name,
    table: (shown) => el("div", { class: "scroll" }, el("table", { class: "conn-table" },
      el("thead", {}, el("tr", {}, ["Name", "Made", "Last used", ""].map((t) => el("th", { scope: "col", text: t })))),
      el("tbody", {}, shown.map((t) => el("tr", {},
        el("td", { text: t.name }),
        el("td", { text: day(t.created_at) }),
        el("td", { text: t.last_used_at ? day(t.last_used_at) : "Never" }),
        el("td", { class: "conn-row-actions" },
          el("button", { type: "button", class: "btn", onclick: () => void removeToken(t), text: "Remove" }))))))),
  });
}

function tokenSection(): (HTMLElement | null)[] {
  const url = `${location.origin}/mcp`;
  return [
    tokens.error ? el("p", { class: "error", role: "alert", text: tokens.error }) : null,
    tokens.notice ? el("p", { class: "good", role: "status", text: tokens.notice }) : null,
    made ? el("div", { class: "panel conn-form" },
      el("p", { class: "good", role: "status", text: `Token ${made.name} made. Copy it now: it is not shown again.` }),
      el("p", {}, el("code", { text: made.token })),
      el("p", { class: "dim" }, "For Claude Code: ",
        el("code", { text: `claude mcp add --transport http mfactory ${url} --header "Authorization: Bearer <token>"` }))) : null,
    formPanel("New API token", [
      input("Name", tokenName, (v) => { tokenName = v; }, { required: true, help: "What will use it, such as the laptop it is on" }),
    ], () => void createToken(), undefined, "Create token"),
    tokens.data ? tokenTable(tokens.data.tokens) : tokens.error ? null : el("p", { class: "dim", text: "Loading…" }),
  ];
}

export function accountView(redraw: () => void): HTMLElement[] {
  account.ensure(redraw);
  tokens.ensure(redraw);
  return account.page("Account", "Your name, password, and the accounts that are yours.", null, (data) => {
    const mine = (profile ??= { name: data.name, accounts: { ...data.accounts } });
    const teams = Object.entries(data.teams).map(([slug, admin]) => (admin ? `${slug} (admin)` : slug)).join(", ");
    return [
      el("p", { class: "sub" }, "Signed in as ", el("code", { text: data.username }),
        data.org_admin ? ", organization admin." : ".", teams ? ` Teams: ${teams}.` : " You are in no team."),
      data.org_admin && !data.accounts.github && !data.accounts.jira
        ? el("div", { class: "notice", text: "No GitHub or Jira account is linked to you, so your /mfactory replies there are refused. Add yours under Profile." })
        : null,
      formPanel("Profile", [
        input("Name", mine.name, (v) => { mine.name = v; }),
        ...PROVIDERS.map((p) => input(p.label, mine.accounts[p.key] ?? "", (v) => { mine.accounts[p.key] = v; }, { help: p.help })),
      ], () => void saveProfile()),
      formPanel("Password", [
        input("Current password", passwords.current, (v) => { passwords.current = v; }, { type: "password", required: true }),
        input("New password", passwords.new, (v) => { passwords.new = v; }, { type: "password", required: true, help: "At least 8 characters" }),
      ], () => void savePassword(), undefined, "Change password"),
      ...tokenSection().filter((node): node is HTMLElement => node !== null),
    ];
  });
}

export function resetAccount(): void {
  profile = null;
  passwords = { current: "", new: "" };
  tokenName = "";
  made = null;
  account.reset();
  tokens.reset();
}
