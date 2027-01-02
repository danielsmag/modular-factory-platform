// The Planner panel: a chat about everything the platform has, beside any page. A worker answers a message, so the
// panel asks for the conversation each second until the answer is there, and shows what the planner looks at meanwhile.
import { WRITE_HEADERS, errorOf } from "../lib/api";
import { el } from "../lib/dom";
import { mdPreview } from "../lib/markdown-view";
import { bindWidthGrip, storedWidth } from "../lib/pane-resize";
import { jobKey, jobsRoute } from "./job-route";

type Call = { tool: string; args: Record<string, unknown>; status: "running" | "ok" | "error"; change?: boolean };
type Message = {
  id: number;
  conversation: number;
  question: string;
  status: "waiting" | "working" | "answered" | "failed";
  answer: string;
  error: string;
  calls: Call[];
  model: string;
  tokens: number | null;
  cost_usd: number | null;
};
type Conversation = { id: number; title: string; at: string };

const API = "/api/v1/planner";
const OPEN_KEY = "mfactory.planner.open";
const TALK_KEY = "mfactory.planner.conversation";
const WIDTH = { cssVar: "--planner-w", key: "mfactory.planner.width", min: 320, fallback: 420 };
const POLL_MS = 1000;
const RETRY_MS = 4000;
const MAX_CHARS = 4000;
const TITLE_CHARS = 60;
const EXAMPLES = ["Which of my jobs wait for someone?", "Are any of my jobs duplicates?", "What failed this week, and why?", "What do my open jobs cost so far?", "Every morning at 9, tell me which of my jobs failed"];

const talk = {
  conversation: null as number | null,
  messages: [] as Message[],
  listed: [] as Conversation[],
  /** Why the planner cannot be asked at all, such as no database. */
  off: "",
  /** What went wrong with the last request. */
  problem: "",
  sending: false,
};
let timer = 0;
/** Counts the conversations shown, so an answer that arrives late is not shown in another one. */
let shownCount = 0;

const store = {
  get(key: string): string | null {
    try { return localStorage.getItem(key); } catch { return null; }
  },
  set(key: string, value: string | null): void {
    try {
      if (value === null) localStorage.removeItem(key);
      else localStorage.setItem(key, value);
    } catch { /* storage can be missing */ }
  },
};

const isOpen = (m: Message): boolean => m.status === "waiting" || m.status === "working";

class Refused extends Error {
  constructor(message: string, readonly status: number) { super(message); }
}

async function ask<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${API}${path}`, { cache: "no-store", ...init });
  const data: unknown = await res.json().catch(() => null);
  if (!res.ok) throw new Refused(errorOf(data, `the platform answered ${res.status}`).message, res.status);
  return data as T;
}

const said = (e: unknown): string => e instanceof Refused ? e.message : "the platform does not answer";

/** What "this job" means: the page that is open, in words. */
function pageContext(): string {
  const route = jobsRoute(location.hash);
  if (route.kind === "job") {
    const step = route.panel?.kind === "step" ? `, step ${route.panel.step}` : "";
    return `job ${jobKey(route.id)}${step}`;
  }
  const parts = location.hash.replace(/^#\/?/, "").split("?")[0]?.split("/").filter(Boolean) ?? [];
  return parts.length ? `the page ${parts.join(" / ")}`.slice(0, 300) : "";
}

/** The browser's time zone, such as `Europe/Paris`: when "at 9" is. */
const timeZone = (): string => Intl.DateTimeFormat().resolvedOptions().timeZone ?? "";

const LOOKS: Record<string, string> = {
  list_projects: "Listed the projects",
  list_pipes: "Listed the pipes",
  show_pipe: "Read a pipe",
  read_project_file: "Read a project file",
  list_jobs: "Listed the jobs",
  job_status: "Read a job",
  read_job_file: "Read a job's file",
  list_runs: "Listed the runs of a job",
  read_run: "Read a run",
  list_desks: "Listed the job desks",
  list_connections: "Listed the connections",
  list_policies: "Read the policies",
  job_log: "Read the log of a job",
  who_can_hold: "Listed who can have a job",
  create_job: "Started a job",
  assign_job: "Assigned a job",
  set_priority: "Changed the priority of a job",
  set_effort: "Changed the effort of a job",
  make_job_wait: "Made a job wait",
  continue_job: "Continued a job",
  open_sub_job: "Opened a sub job",
  report_outcome: "Answered a step",
  run_pipe: "Started agents on a sub job",
  stop_job: "Stopped a job",
  list_findings: "Listed what the planner found",
  list_budgets: "Read the budgets",
  set_budget: "Changed a budget",
  remove_budget: "Removed a budget",
  list_scheduled_questions: "Listed the scheduled questions",
  schedule_question: "Scheduled a question",
  change_scheduled_question: "Changed a scheduled question",
  delete_scheduled_question: "Deleted a scheduled question",
};
/** The arguments that name a job. A model may give its id without the key's prefix. */
const JOB_ARGS = ["job_id", "other_job", "duplicate_of"];

function callRow(call: Call): HTMLElement {
  const args = Object.entries(call.args).map(([name, value]) => {
    const text = String(value);
    return `${name} ${JOB_ARGS.includes(name) && /^\d+$/.test(text) ? jobKey(Number(text)) : text}`;
  }).join(", ");
  const failed = call.status === "error";
  const label = LOOKS[call.tool] ?? call.tool;
  const note = call.status === "running" ? "…" : failed && !call.change ? " (not found or not allowed)" : "";
  return linkJobs(el("li", { class: `pl-call${failed ? " missed" : ""}` },
    el("span", { text: failed && call.change ? `Not done: ${label.toLowerCase()}` : label }), args ? el("code", { text: args }) : null, note,
    call.status === "ok" && ["schedule_question", "change_scheduled_question"].includes(call.tool) ? el("a", { class: "pl-see", href: "#/planner", text: "See it" }) : null));
}

/** Makes each MF-57 in rendered text a link to its job. Only text nodes change, so nothing becomes markup. */
function linkJobs(root: HTMLElement): HTMLElement {
  const walker = document.createTreeWalker(root, NodeFilter.SHOW_TEXT);
  const found: Text[] = [];
  while (walker.nextNode()) {
    const node = walker.currentNode as Text;
    if (/\bMF-\d+\b/.test(node.data) && !node.parentElement?.closest("a, pre")) found.push(node);
  }
  for (const node of found) {
    const parts = node.data.split(/\b(MF-\d+)\b/);
    node.replaceWith(...parts.map((part, at) => at % 2 ? el("a", { href: `#/jobs/${part.slice(3)}`, text: part }) : part));
  }
  return root;
}

/** What the planner answered, as markdown. It may repeat a link that somebody put in an issue, so each says where it goes. */
export function answerView(text: string): HTMLElement {
  const answer = linkJobs(mdPreview(text, { extra: "sp-md", resolveHref: (href) => href.startsWith("#/") ? href : null }));
  for (const link of answer.querySelectorAll<HTMLAnchorElement>("a[target]")) link.title = link.href;
  return answer;
}

function messageView(m: Message): HTMLElement {
  const looked = m.calls.filter((c) => !c.change);
  const changed = m.calls.filter((c) => c.change);
  const calls = looked.length
    ? el("details", { class: "pl-calls", open: isOpen(m) },
        el("summary", { text: looked.length === 1 ? "1 look-up" : `${looked.length} look-ups` }),
        el("ul", null, looked.map(callRow)))
    : null;
  // Never folded away, also when the answer fails: these happened.
  const changes = changed.length
    ? el("div", { class: "pl-calls pl-changes" }, el("strong", { text: "Changes" }), el("ul", null, changed.map(callRow)))
    : null;
  let answer: HTMLElement;
  if (m.status === "waiting") answer = el("p", { class: "muted", text: "Waiting for a worker…" });
  else if (m.status === "working") answer = el("p", { class: "muted", text: m.calls.length ? "Working on it…" : "Thinking…" });
  else if (m.status === "failed") answer = el("p", { class: "pl-error", text: `No answer: ${m.error}` });
  else answer = answerView(m.answer);
  const spent = [
    m.tokens === null ? "" : `${m.tokens.toLocaleString()} tokens`,
    m.cost_usd === null ? "" : `about $${m.cost_usd.toFixed(3)}`,
  ].filter(Boolean).join(", ");
  return el("article", { class: "pl-turn" },
    el("p", { class: "pl-asked", text: m.question }),
    calls, changes, answer,
    spent ? el("p", { class: "muted pl-spent", title: m.model, text: spent }) : null);
}

/** Opens the panel with a question in a new conversation, for the reader to send. Set while the panel is there. */
let openWith: (question: string) => void = () => {};
export const askPlanner = (question: string): void => openWith(question);

export function startPlannerChat(): () => void {
  const host = document.getElementById("planner-panel");
  const toggle = document.getElementById("planner-toggle");
  if (!host || !toggle) return () => undefined;
  const gone = new AbortController();

  const widthMax = (): number => Math.max(WIDTH.min, Math.round(window.innerWidth * 0.6));
  document.documentElement.style.setProperty(WIDTH.cssVar, `${storedWidth(WIDTH.key, WIDTH.fallback, WIDTH.min, widthMax())}px`);
  const grip = el("div", { class: "panel-grip", role: "separator", tabindex: 0, "aria-orientation": "vertical", "aria-label": "Resize the planner", title: "Drag to resize. Double click to reset." });
  bindWidthGrip(grip, { ...WIDTH, max: widthMax(), fromRight: false });

  const picker = el("select", { class: "sp-pick", "aria-label": "Conversation", onchange: () => { show(Number(picker.value) || null); box.focus(); } });
  const thread = el("div", { class: "sp-body pl-thread", role: "log", "aria-label": "Conversation with the planner" });
  const problem = el("p", { class: "pl-error", role: "alert" });
  const box = el("textarea", {
    rows: 3, maxlength: MAX_CHARS, placeholder: "Ask, change a job, or schedule: every Monday at 9, tell me…", "aria-label": "Message to the planner",
    oninput: () => controls(),
    onkeydown: (ev: KeyboardEvent) => {
      if (ev.key !== "Enter" || ev.shiftKey || ev.isComposing) return;
      ev.preventDefault();
      void send();
    },
  });
  const button = el("button", { type: "submit", class: "btn primary", text: "Ask" });
  const form = el("form", { class: "pl-form", onsubmit: (ev: Event) => { ev.preventDefault(); void send(); } },
    problem, box,
    el("div", { class: "pl-actions" }, el("span", { class: "muted", text: "It can change jobs and budgets as you. Every change is logged." }), button));
  host.replaceChildren(grip,
    el("div", { class: "sp-head" },
      el("div", { class: "sp-title" }, el("h2", { class: "sp-name", text: "Planner" }), picker),
      el("div", { class: "sp-controls" },
        el("button", { type: "button", class: "sp-btn", title: "New conversation", "aria-label": "New conversation", onclick: () => { show(null); box.focus(); } }, el("span", { "aria-hidden": "true", text: "+" })),
        el("button", { type: "button", class: "sp-btn", title: "Close the planner", "aria-label": "Close the planner", onclick: () => setOpen(false) }, el("span", { "aria-hidden": "true", text: "✕" })))),
    thread, form);

  function controls(): void {
    const waiting = talk.messages.some(isOpen);
    button.disabled = Boolean(talk.off) || talk.sending || waiting || !box.value.trim();
    box.disabled = Boolean(talk.off);
    problem.textContent = talk.problem;
    problem.hidden = !talk.problem;
  }

  function draw(): void {
    picker.replaceChildren(
      el("option", { value: "", text: "New conversation", selected: talk.conversation === null }),
      ...talk.listed.map((c) => el("option", { value: c.id, selected: c.id === talk.conversation, text: c.title.length > TITLE_CHARS ? `${c.title.slice(0, TITLE_CHARS)}…` : c.title })));
    const atEnd = thread.scrollHeight - thread.scrollTop - thread.clientHeight < 40;
    if (talk.off) thread.replaceChildren(el("p", { class: "muted", text: `The planner cannot be asked: ${talk.off}.` }));
    else if (!talk.messages.length && talk.conversation === null) {
      thread.replaceChildren(
        el("p", { class: "muted", text: "Ask about your jobs, projects, runs and costs, ask for a change to a job or a budget, or have a question answered each hour, day or week. Each answer spends model tokens." }),
        el("div", { class: "pl-examples" }, EXAMPLES.map((text) => el("button", { type: "button", class: "btn", text, onclick: () => { box.value = text; controls(); box.focus(); } }))));
    } else thread.replaceChildren(...talk.messages.map(messageView));
    if (atEnd) thread.scrollTop = thread.scrollHeight;
    controls();
  }

  async function list(): Promise<void> {
    try {
      const found = await ask<{ error: string | null; conversations: Conversation[] }>("");
      talk.off = found.error ?? "";
      talk.listed = found.conversations;
    } catch (e) {
      talk.problem = said(e);
    }
    draw();
  }

  /** Reads the open conversation, and again while an answer is on its way. */
  async function load(): Promise<void> {
    clearTimeout(timer);
    const { conversation } = talk;
    const shown = shownCount;
    if (conversation === null || host?.hidden || gone.signal.aborted) return;
    let next = 0;
    try {
      const { messages } = await ask<{ messages: Message[] }>(`/conversations/${conversation}`);
      if (shown !== shownCount) return;
      const changed = JSON.stringify(messages) !== JSON.stringify(talk.messages) || Boolean(talk.problem);
      talk.messages = messages;
      talk.problem = "";
      if (changed) draw();
      if (messages.some(isOpen)) next = POLL_MS;
    } catch (e) {
      if (shown !== shownCount) return;
      if (e instanceof Refused && e.status === 404) return show(null); // another user's, or a fresh database
      talk.problem = said(e);
      controls();
      next = RETRY_MS;
    }
    if (next && !gone.signal.aborted) timer = window.setTimeout(() => void load(), next);
  }

  function show(conversation: number | null): void {
    clearTimeout(timer);
    shownCount += 1;
    Object.assign(talk, { conversation, messages: [], problem: "" });
    store.set(TALK_KEY, conversation === null ? null : String(conversation));
    draw();
    void load();
  }

  async function send(): Promise<void> {
    const question = box.value.trim();
    if (!question || button.disabled) return;
    const shown = shownCount;
    Object.assign(talk, { sending: true, problem: "" });
    controls();
    try {
      const made = await ask<Message>("/messages", {
        method: "POST", headers: WRITE_HEADERS, body: JSON.stringify({ question, conversation: talk.conversation, context: pageContext(), tz: timeZone() }),
      });
      talk.sending = false;
      if (shown === shownCount) {
        box.value = "";
        talk.conversation = made.conversation;
        talk.messages = [...talk.messages, made];
        store.set(TALK_KEY, String(made.conversation));
        draw();
        thread.scrollTop = thread.scrollHeight;
        void load();
      }
      void list();
    } catch (e) {
      Object.assign(talk, { sending: false, problem: said(e) });
      controls();
    }
  }

  function setOpen(open: boolean, focus = true): void {
    if (!host || !toggle) return;
    host.hidden = !open;
    toggle.setAttribute("aria-expanded", String(open));
    store.set(OPEN_KEY, open ? "1" : null);
    clearTimeout(timer);
    if (open) {
      draw();
      void list();
      void load();
    }
    if (focus) (open ? box : toggle).focus();
  }

  openWith = (question) => {
    show(null);
    box.value = question;
    setOpen(true);
  };
  toggle.addEventListener("click", () => setOpen(Boolean(host.hidden)), { signal: gone.signal });
  // Escape closes the panel the focus is in, and not also the one of the page.
  host.addEventListener("keydown", (ev) => {
    if (ev.key !== "Escape" || ev.defaultPrevented || ev.isComposing) return;
    ev.preventDefault();
    ev.stopPropagation();
    setOpen(false);
  }, { signal: gone.signal });

  talk.conversation = Number(store.get(TALK_KEY)) || null;
  setOpen(store.get(OPEN_KEY) === "1", false);
  return () => {
    openWith = () => {};
    gone.abort();
    clearTimeout(timer);
  };
}
