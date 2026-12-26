// Settings, Job desks: each desk with its projects, teams and people. An organization's admin manages every desk;
// a team's admin, the desks they made, with what the platform offers them.
import { el } from "../lib/dom";
import { input, select } from "./connections";
import { Loaded, formPanel } from "./people-common";

export type Desk = { id: number; name: string; projects: string[]; teams: string[]; users: string[]; manage: boolean };
export type DeskListing = {
  desks: Desk[];
  /** Whether this user may make a desk. */
  create: boolean;
  choices: { projects: string[]; teams: { slug: string; name: string }[]; people: { username: string; name: string }[] };
};

type Kind = "projects" | "teams" | "users";
type Draft = { id: number | null; name: string } & Record<Kind, string[]>;

export const desks = new Loaded<DeskListing>("/desks");
let draft: Draft | null = null;

const KINDS: { kind: Kind; label: string; add: string }[] = [
  { kind: "projects", label: "Projects", add: "Add a project" },
  { kind: "teams", label: "Teams", add: "Add a team" },
  { kind: "users", label: "Users", add: "Add a user" },
];

function options(kind: Kind, choices: DeskListing["choices"]): { value: string; text: string }[] {
  if (kind === "projects") return choices.projects.map((p) => ({ value: p, text: p }));
  if (kind === "teams") return choices.teams.map((t) => ({ value: t.slug, text: `${t.name} (${t.slug})` }));
  return choices.people.map((p) => ({ value: p.username, text: `${p.name} (${p.username})` }));
}

function start(desk: Desk | null): void {
  draft = desk
    ? { id: desk.id, name: desk.name, projects: [...desk.projects], teams: [...desk.teams], users: [...desk.users] }
    : { id: null, name: "", projects: [], teams: [], users: [] };
  desks.redraw();
}

function close(): void {
  draft = null;
  desks.redraw();
}

async function save(): Promise<void> {
  if (!draft) return;
  const { id, ...body } = draft;
  const made = await desks.change(`Saved ${body.name}.`, id === null ? "POST" : "PUT", id === null ? "/desks" : `/desks/${id}`, body);
  if (made) close();
}

function remove(desk: Desk): void {
  if (window.confirm(`Delete the desk ${desk.name}? Its people lose what only this desk gave them.`))
    void desks.change(`Deleted ${desk.name}.`, "DELETE", `/desks/${desk.id}`);
}

/** One of a desk's lists in the form: a dropdown that adds, and what is in it, each removable. */
function picker(form: Draft, { kind, label, add }: (typeof KINDS)[number], choices: DeskListing["choices"]): HTMLElement {
  const left = options(kind, choices).filter((o) => !form[kind].includes(o.value));
  return el("div", { class: "desk-picker" },
    select(label, "", left, (value) => {
      form[kind] = [...form[kind], value];
      desks.redraw();
    }, { placeholder: add, disabled: !left.length }),
    el("div", { class: "desk-chips" }, form[kind].map((value) => el("button", {
      type: "button", class: "chip", "aria-label": `Remove ${value}`, text: `${value} ×`,
      onclick: () => {
        form[kind] = form[kind].filter((v) => v !== value);
        desks.redraw();
      },
    }))));
}

function form(current: Draft, choices: DeskListing["choices"]): HTMLElement {
  return formPanel(current.id === null ? "Add a desk" : "Edit the desk", [
    input("Name", current.name, (v) => { current.name = v; }, { required: true }),
    ...KINDS.map((k) => picker(current, k, choices)),
  ], () => void save(), close);
}

function panel(desk: Desk): HTMLElement {
  return el("section", { class: "panel flush tbox", "aria-label": desk.name },
    el("div", { class: "tbox-bar" },
      el("h3", { class: "tbox-title" }, desk.name),
      desk.manage ? el("div", { class: "conn-actions" },
        el("button", { type: "button", class: "btn", onclick: () => start(desk), text: "Edit" }),
        el("button", { type: "button", class: "btn danger", onclick: () => remove(desk), text: "Delete" })) : null),
    el("div", { class: "scroll" }, el("table", { class: "conn-table" },
      el("tbody", {}, KINDS.map(({ kind, label }) => el("tr", {},
        el("th", { scope: "row", text: label }),
        el("td", {}, desk[kind].length
          ? el("div", { class: "desk-chips" }, desk[kind].map((v) => el("span", { class: "chip", text: v })))
          : el("span", { class: "dim", text: "None" })))))))) ;
}

export function desksView(redraw: () => void): HTMLElement[] {
  desks.ensure(redraw);
  const add = desks.data?.create && !draft
    ? el("button", { type: "button", class: "btn primary", onclick: () => start(null), text: "Add desk" })
    : null;
  return desks.page("Job desks", "A desk is some projects and who is on it. Being on a desk opens its projects: their jobs can be seen, started and answered.", add, (data) => [
    draft ? form(draft, data.choices) : null,
    data.desks.length ? null : el("div", { class: "empty", text: data.create ? "No desks yet." : "You are on no desk." }),
    ...data.desks.filter((desk) => desk.id !== draft?.id).map(panel),
  ]);
}

export function resetDesks(): void {
  draft = null;
  desks.reset();
}
