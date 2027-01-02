// Settings, Budgets: what the organization and each project spent on models this month, and the cap on it. The
// organization's admin sets the caps; others see the projects they see.
import { el } from "../lib/dom";
import { plural, usd, when } from "../lib/format";
import { input } from "./connections";
import type { Alert } from "./alerts";
import { budgetWarnings } from "./job-data";
import { Loaded, formPanel } from "./people-common";

export type Budget = {
  /** "" for the organization. */
  project: string;
  spent_usd: number;
  /** What the whole month will cost at the pace of the last days. */
  expected_usd: number;
  /** Runs whose cost is not known, which the sums leave out. */
  unpriced: number;
  monthly_usd: number | null;
  /** "expected": the cap is reached this month when it goes on so, at `runs_out_at`. */
  warning: "reached" | "expected" | null;
  runs_out_at: string | null;
  set_by: string;
  via: "page" | "planner";
  set_at: string | null;
};
/** `organization` is null for who may not see it. `month` is as 2027-01. */
type Listing = { month: string; organization: Budget | null; projects: Budget[] };

export const budgets = new Loaded<Listing>("/budgets");
let form: { project: string; amount: string } | null = null;

const nameOf = (project: string): string => project || "Organization";

function open(budget: Budget | null): void {
  form = budget && { project: budget.project, amount: budget.monthly_usd === null ? "" : String(budget.monthly_usd) };
  budgets.notice = budgets.error = "";
  budgets.redraw();
}

async function save(): Promise<void> {
  if (!form) return;
  const { project, amount } = form;
  const typed = amount.replace(/[$,\s]/g, "");
  if (typed && !/^(\d+\.?\d*|\.\d+)$/.test(typed)) {
    budgets.error = `"${amount}" is not an amount in dollars.`;
    budgets.redraw();
    return;
  }
  const path = project ? `/budgets/projects/${encodeURIComponent(project)}` : "/budgets/organization";
  const done = typed ? `Saved the budget of ${nameOf(project)}.` : `Removed the budget of ${nameOf(project)}.`;
  if (await budgets.change(done, "PUT", path, { monthly_usd: typed ? Number(typed) : null })) {
    form = null;
    budgets.redraw();
  }
}

/** "14 January", in UTC as the months are. */
const day = (at: string | null): string => at ? new Date(at).toLocaleString("en-GB", { day: "numeric", month: "long", timeZone: "UTC" }) : "";

function left(budget: Budget): HTMLElement | null {
  if (budget.monthly_usd === null) return null;
  if (budget.warning === "reached") return el("span", { class: "chip bad", text: "Reached" });
  return el("span", {}, usd(budget.monthly_usd - budget.spent_usd),
    budget.warning ? [" ", el("span", { class: "chip wait", text: `Until about ${day(budget.runs_out_at)}` })] : null);
}

function row(budget: Budget, admin: boolean): HTMLElement {
  const capped = budget.monthly_usd !== null;
  const who = budget.set_by ? `${budget.set_by}${budget.via === "planner" ? " with the planner" : ""}, ${when(budget.set_at)}` : when(budget.set_at);
  return el("tr", {},
    budget.project ? el("td", { class: "mono", text: budget.project }) : el("td", {}, el("strong", { text: "Organization" })),
    el("td", { text: usd(budget.spent_usd) }),
    el("td", { text: usd(budget.expected_usd) }),
    capped ? el("td", { text: usd(budget.monthly_usd as number) }) : el("td", { class: "dim", text: "No cap" }),
    el("td", {}, left(budget)),
    el("td", { class: "dim", text: budget.set_at ? who : "" }),
    el("td", { class: "conn-row-actions" }, admin
      ? el("button", {
        type: "button", class: "btn", text: capped ? "Change" : "Set",
        "aria-label": `${capped ? "Change" : "Set"} the budget of ${nameOf(budget.project)}`, onclick: () => open(budget),
      })
      : null));
}

/** Runs the sums leave out, or null when there are none. */
function unpriced(data: Listing): HTMLElement | null {
  const runs = data.organization?.unpriced ?? data.projects.reduce((sum, p) => sum + p.unpriced, 0);
  return runs ? el("p", { class: "dim tbox-note" },
    `The cost of ${plural(runs, "run")} this month is not known, and not counted. When the model has no price, add it to `,
    el("code", { text: "[prices]" }), " in ", el("code", { text: "platform.toml" }), ". Agents that run elsewhere never have one.") : null;
}

/** `admin` also holds with sign-in off. */
export function budgetsView(redraw: () => void, admin: boolean): HTMLElement[] {
  budgets.ensure(redraw);
  const sub = "What was spent on models this month, estimated from list prices, and what the month will cost at the pace of the last 7 days. When a budget is reached, agents start no new steps until it is raised or the next month begins (UTC).";
  return budgets.page("Budgets", sub, null, (data) => {
    const rows = [...(data.organization ? [data.organization] : []), ...data.projects];
    const month = new Date(`${data.month}-01T00:00:00Z`).toLocaleString("en", { month: "long", year: "numeric", timeZone: "UTC" });
    return [
      form ? formPanel(`Budget of ${nameOf(form.project)}`, [
        input("Dollars a month", form.amount, (v) => { if (form) form.amount = v; }, { placeholder: "No cap", help: "Leave it empty for no cap. With 0, no agent starts." }),
      ], () => void save(), () => open(null)) : null,
      rows.length ? el("section", { class: "panel flush tbox", "aria-label": `Budgets for ${month}` },
        el("div", { class: "tbox-bar" }, el("h3", { class: "tbox-title", text: month })),
        el("div", { class: "scroll" }, el("table", { class: "conn-table" },
          el("thead", {}, el("tr", {}, ["Budget of", "Spent", "Expected by month end", "Monthly cap", "Left", "Set by", ""].map((t) => el("th", { scope: "col", text: t })))),
          el("tbody", {}, rows.map((budget) => row(budget, admin))))),
        data.organization ? el("p", { class: "dim tbox-note", text: "The organization's is every project together, and the planner." }) : null,
        unpriced(data)) : el("div", { class: "empty", text: "You see no projects." }),
    ];
  });
}

export function resetBudgets(): void {
  form = null;
  budgets.reset();
}

/** The budgets that are reached or will be this month, as the home page's alerts. The API gives them to admins only. */
export function budgetAlerts(): Alert[] {
  const slot = budgetWarnings();
  return (slot.state === "ready" ? slot.data.budgets : []).map((budget) => {
    const name = budget.project || "The organization";
    const sums = `${usd(budget.spent_usd)} of ${usd(budget.monthly_usd as number)} spent`;
    const reached = budget.warning === "reached";
    return {
      // The month is in it, so that a dismissed one shows again when the next month's runs out too.
      key: `budget:${budget.project}:${new Date().toISOString().slice(0, 7)}:${budget.warning}:${budget.monthly_usd}`,
      tag: reached ? "Budget reached" : "Budget runs out",
      bad: reached,
      text: [reached ? `${name}: no agent starts until it is raised · ` : `${name}: about ${day(budget.runs_out_at)} at the pace of the last days · `,
        el("span", { class: "dim", text: sums })],
      actions: el("a", { class: "btn", href: "#/config/budgets", "aria-label": `See the budget of ${nameOf(budget.project)}`, text: "See budgets" }),
    };
  });
}
