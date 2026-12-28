// Settings, Teams: each team with its members. The organization's admin makes teams; a team's admin, its members.
import { el } from "../lib/dom";
import { input, select } from "./connections";
import { Loaded, check, formPanel } from "./people-common";

type Member = { username: string; name: string; admin: boolean };
type Team = { slug: string; name: string; does: string; manage: boolean; members: Member[] };
type Listing = { teams: Team[]; people: { username: string; name: string }[] };

export const teams = new Loaded<Listing>("/teams");
let adding: { slug: string; name: string } | null = null;
/** What each team's "Add a member" row holds, by team. */
const picked: Record<string, { username: string; admin: boolean }> = {};

const at = (slug: string, username?: string): string =>
  `/teams/${encodeURIComponent(slug)}` + (username ? `/members/${encodeURIComponent(username)}` : "");

async function addTeam(): Promise<void> {
  if (!adding) return;
  if (await teams.change(`Added ${adding.slug}.`, "POST", "/teams", adding)) {
    adding = null;
    teams.redraw();
  }
}

function removeTeam(team: Team): void {
  if (window.confirm(`Delete the team ${team.slug}? Its projects then belong to the whole organization.`))
    void teams.change(`Deleted ${team.slug}.`, "DELETE", at(team.slug));
}

function removeMember(team: Team, member: Member): void {
  if (window.confirm(`Remove ${member.username} from ${team.slug}?`))
    void teams.change(`Removed ${member.username} from ${team.slug}.`, "DELETE", at(team.slug, member.username));
}

function addRow(team: Team, people: Listing["people"]): HTMLElement {
  const choice = (picked[team.slug] ??= { username: "", admin: false });
  const others = people.filter((p) => !team.members.some((m) => m.username === p.username));
  return el("div", { class: "team-add" },
    select("Add a member", choice.username, others.map((p) => ({ value: p.username, text: `${p.name} (${p.username})` })),
      (v) => { choice.username = v; teams.redraw(); }, { placeholder: "Choose a user…" }),
    check("Team admin", choice.admin, (on) => { choice.admin = on; }),
    el("button", {
      type: "button", class: "btn", text: "Add", disabled: !choice.username,
      onclick: () => {
        const { username, admin } = choice;
        delete picked[team.slug];
        void teams.change(`Added ${username} to ${team.slug}.`, "PUT", at(team.slug, username), { admin });
      },
    }));
}

/** What each team's "What it does" field holds while it is changed, by team. */
const described: Record<string, string> = {};

/** What the team does, which agents read when they propose sub jobs. Who manages the team writes it. */
function doesRow(team: Team): HTMLElement | null {
  if (!team.manage) return team.does ? el("p", { class: "sub tbox-note", text: team.does }) : null;
  return el("div", { class: "team-add team-does" },
    input("What it does", described[team.slug] ?? team.does, (v) => { described[team.slug] = v; }, { help: "In a line, such as: Owns the API and its database. Agents read it to know which team to ask." }),
    el("button", {
      type: "button", class: "btn", text: "Save",
      onclick: async () => {
        const does = described[team.slug];
        if (does !== undefined && await teams.change(`Saved ${team.slug}.`, "PUT", at(team.slug), { does })) delete described[team.slug];
      },
    }));
}

function teamPanel(team: Team, people: Listing["people"], orgAdmin: boolean): HTMLElement {
  return el("section", { class: "panel flush tbox", "aria-label": team.name },
    el("div", { class: "tbox-bar" },
      el("h3", { class: "tbox-title" }, team.name, " ", el("span", { class: "dim mono", text: team.slug })),
      orgAdmin ? el("button", { type: "button", class: "btn danger", onclick: () => removeTeam(team), text: "Delete team" }) : null),
    doesRow(team),
    team.members.length ? el("div", { class: "scroll" }, el("table", { class: "conn-table" },
      el("thead", {}, el("tr", {}, ["Username", "Name", "Role", ""].map((t) => el("th", { scope: "col", text: t })))),
      el("tbody", {}, team.members.map((m) => el("tr", {},
        el("td", { class: "mono", text: m.username }),
        el("td", { text: m.name }),
        el("td", { text: m.admin ? "Team admin" : "Member" }),
        el("td", { class: "conn-row-actions" }, team.manage ? [
          el("button", {
            type: "button", class: "btn", text: m.admin ? "Make member" : "Make admin",
            onclick: () => void teams.change(`Saved ${m.username}.`, "PUT", at(team.slug, m.username), { admin: !m.admin }),
          }),
          el("button", { type: "button", class: "btn danger", onclick: () => removeMember(team, m), text: "Remove" }),
        ] : null)))))) : el("p", { class: "dim tbox-note", text: "No members yet." }),
    team.manage ? addRow(team, people) : null);
}

export function teamsView(redraw: () => void, orgAdmin: boolean): HTMLElement[] {
  teams.ensure(redraw);
  const add = orgAdmin && !adding
    ? el("button", { type: "button", class: "btn primary", onclick: () => { adding = { slug: "", name: "" }; teams.redraw(); }, text: "Add team" })
    : null;
  return teams.page("Teams", orgAdmin ? "The organization's teams. A project names its team in its file." : "The teams you are in.", add, (data) => [
    adding ? formPanel("Add a team", [
      input("Team id", adding.slug, (v) => { if (adding) adding.slug = v; }, { required: true, help: "What a project names it by: letters, digits, - and _" }),
      input("Name", adding.name, (v) => { if (adding) adding.name = v; }),
    ], () => void addTeam(), () => { adding = null; teams.redraw(); }) : null,
    data.teams.length ? null : el("div", { class: "empty", text: orgAdmin ? "No teams yet." : "You are in no team." }),
    ...data.teams.map((team) => teamPanel(team, data.people, orgAdmin)),
  ]);
}

export function resetTeams(): void {
  adding = null;
  for (const slug of Object.keys(picked)) delete picked[slug];
  for (const slug of Object.keys(described)) delete described[slug];
  teams.reset();
}
