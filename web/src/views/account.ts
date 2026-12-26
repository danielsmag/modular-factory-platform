// Settings, Account: a user's own name, tracker accounts and password.
import { el } from "../lib/dom";
import { input } from "./connections";
import { Loaded, PROVIDERS, formPanel, type Person } from "./people-common";

export const account = new Loaded<Person>("/account");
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

export function accountView(redraw: () => void): HTMLElement[] {
  account.ensure(redraw);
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
    ];
  });
}

export function resetAccount(): void {
  profile = null;
  passwords = { current: "", new: "" };
  account.reset();
}
