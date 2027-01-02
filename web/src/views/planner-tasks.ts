// The questions a person has the planner answer each hour, day or week. They make and change one by text, in the
// chat. The Planner page lists them with what was answered last, and can pause and delete one. An answer nobody has read yet is an alert on the home page.
//
// What is shown comes with /planner.json, which planner.ts asks for.
import { el } from "../lib/dom";
import { ago, when } from "../lib/format";
import { request } from "../lib/slots";
import { tableBox } from "../lib/table-box";
import type { Alert } from "./alerts";
import { answerView, askPlanner } from "./planner-chat";

export type Task = {
  id: number;
  question: string;
  /** In words, such as `every day at 09:00 (Europe/Paris)`. */
  when: string;
  enabled: boolean;
  /** Null while it is paused. */
  next_due: string | null;
  unread: boolean;
  last: { asked_at: string; status: "waiting" | "working" | "answered" | "failed"; answer: string; error: string; cost_usd: number | null } | null;
};
type Hooks = { redraw: () => void; reload: () => Promise<void> };

const API = "/api/v1/planner/tasks";
const TITLE_CHARS = 120;

/** The answers the reader has opened, by the question's id. */
const opened = new Set<number>();
/** The answers marked as read by opening them. Each once: a redraw opens them again. */
const marked = new Set<string>();
/** The question the reader is asked about deleting, 0 for none. */
let deleting = 0;
let sending = false;
/** What went wrong with the last write, and the question it was about. */
let problem: { id: number; text: string } | null = null;

const short = (text: string): string => text.length > TITLE_CHARS ? `${text.slice(0, TITLE_CHARS)}…` : text;

async function write(id: number, method: "POST" | "PATCH" | "DELETE", path: string, body: unknown, hooks: Hooks): Promise<void> {
  sending = true;
  problem = null;
  hooks.redraw();
  try {
    await request(method, `${API}${path}`, body);
  } catch (error) {
    problem = { id, text: error instanceof Error ? error.message : String(error) };
  }
  sending = false;
  await hooks.reload();
  hooks.redraw();
}

function answerOf(task: Task): HTMLElement | null {
  const last = task.last;
  if (!last) return null;
  if (last.status === "failed") return el("p", { class: "pl-error", text: `No answer: ${last.error}` });
  return last.status === "answered" ? answerView(last.answer) : null;
}

const failed = (id: number): HTMLElement | null =>
  problem?.id === id ? el("span", { class: "error", role: "alert", text: `Not done: ${problem.text}` }) : null;

/** The answers the reader has not read yet, for the home page. */
export function taskAlerts(tasks: Task[], hooks: Hooks): Alert[] {
  return tasks.filter((task) => task.unread && task.last).map((task) => {
    const open = opened.has(task.id);
    const bad = task.last?.status === "failed";
    return {
      tag: "Scheduled",
      bad,
      text: [
        short(task.question), " ",
        el("span", { class: "dim", title: when(task.last?.asked_at), text: `${bad ? "got no answer" : "answered"} ${ago(task.last?.asked_at)}` }),
        ...(open ? [el("div", { class: "pt-answer" }, answerOf(task))] : []),
      ],
      actions: el("div", { class: "pf-actions" },
        el("button", {
          type: "button", class: "btn", "data-focus": `task:${task.id}:show`, "aria-expanded": String(open), text: open ? "Hide" : "Show answer",
          onclick: () => {
            if (open) opened.delete(task.id);
            else opened.add(task.id);
            hooks.redraw();
          },
        }),
        el("button", { type: "button", class: "btn", "data-focus": `task:${task.id}:read`, disabled: sending, text: "Mark as read", onclick: () => void write(task.id, "POST", `/${task.id}/read`, {}, hooks) }),
        failed(task.id)),
    };
  });
}

function row(task: Task, hooks: Hooks): HTMLElement {
  const last = task.last;
  const running = last?.status === "waiting" || last?.status === "working";
  const answer = answerOf(task);
  const ask = (id: number) => (): void => {
    deleting = id;
    hooks.redraw();
  };
  const actions = deleting === task.id
    ? [el("span", { text: "Delete this question?" }),
      el("button", { type: "button", class: "btn danger", "data-focus": `task:${task.id}:delete-yes`, disabled: sending, text: "Delete", onclick: () => void write(task.id, "DELETE", `/${task.id}`, undefined, hooks) }),
      // It takes the place of the button that asked, so the focus lands on it.
      el("button", { type: "button", class: "btn", "data-focus": `task:${task.id}:delete`, text: "Cancel", onclick: ask(0) })]
    : [el("button", {
      type: "button", class: "btn", "data-focus": `task:${task.id}:switch`, disabled: sending, text: task.enabled ? "Pause" : "Continue",
      onclick: () => void write(task.id, "PATCH", `/${task.id}`, { enabled: !task.enabled }, hooks),
    }),
    el("button", { type: "button", class: "btn", title: "Say in the chat what should be different", text: "Change in the chat", onclick: () => askPlanner(`Change my scheduled question "${short(task.question)}": `) }),
    el("button", { type: "button", class: "btn", "data-focus": `task:${task.id}:delete`, disabled: sending, text: "Delete", onclick: ask(task.id) })];
  return el("tr", {},
    el("td", { class: "wrap" }, el("div", { text: task.question }),
      answer ? el("details", {
        open: opened.has(task.id),
        ontoggle: (ev: Event) => {
          if ((ev.target as HTMLDetailsElement).open) {
            opened.add(task.id);
            const key = `${task.id} ${last?.asked_at}`;
            if (!task.unread || marked.has(key)) return;
            marked.add(key);
            void write(task.id, "POST", `/${task.id}/read`, {}, hooks);
          } else opened.delete(task.id);
        },
      }, el("summary", { class: "dim", title: when(last?.asked_at), text: `Last answer, ${ago(last?.asked_at)}` }), el("div", { class: "pt-answer" }, answer)) : null,
      el("div", { class: "pf-actions" }, actions, failed(task.id))),
    el("td", { text: task.when }),
    el("td", {}, el("span", {
      class: `chip ${!task.enabled ? "off" : last?.status === "failed" ? "bad" : task.unread ? "wait" : ""}`.trim(),
      text: !task.enabled ? "Paused" : running ? "Being answered" : last?.status === "failed" ? "No answer" : task.unread ? "New answer" : last ? "Read" : "Not asked yet",
    })),
    el("td", { title: when(task.next_due), text: task.next_due ? when(task.next_due) : "-" }));
}

/** The box of the Planner page. `off` says why nothing is asked on a schedule, "" when it is. */
export function tasksBox(tasks: Task[], off: string, hooks: Hooks): HTMLElement[] {
  if (off) return [el("div", { class: "notice", text: `No question is asked on a schedule: ${off}.` })];
  return [tableBox<Task>({
    id: "tasks", title: "Scheduled questions", items: tasks, rerender: hooks.redraw, paged: true,
    empty: "None yet. Write to the planner in the chat, such as: \"every morning at 9, tell me which of my jobs failed\".",
    text: (task) => task.question, picks: [],
    table: (shown) => el("div", { class: "scroll" }, el("table", { class: "jobs pt-tasks" },
      el("thead", {}, el("tr", {}, ["Question", "Asked", "Status", "Next"].map((text) => el("th", { scope: "col", text })))),
      el("tbody", {}, shown.map((task) => row(task, hooks))))),
  })];
}

/** Opens the chat with the start of a question to schedule: it is made and changed by text. */
export const scheduleButton = (): HTMLElement =>
  el("button", { type: "button", class: "btn primary", "data-focus": "task-new", text: "Schedule in the chat", onclick: () => askPlanner("Every day at 9:00, tell me ") });
