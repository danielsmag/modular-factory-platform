// A job's files: the second sidebar lists them as a tree, and a step's panel shows them on its Files tab.
//
// Which file is open is in the address (`?file=`), so there is nothing to remember here but the sidebar's open state.
import { diffView, isDiffFile } from "../lib/diff";
import { el } from "../lib/dom";
import { fileTree } from "../lib/file-tree";
import { ago } from "../lib/format";
import { isMarkdown, mdMode, mdModeBar, mdPreview } from "../lib/markdown-view";
import * as data from "./job-data";
import type { JobDetail } from "./job-data";
import { go, jobsRoute, stepHref } from "./job-route";

const FILES_OPEN_KEY = "mfactory.files.open";

function readPref(key: string, fallback: boolean): boolean {
  try {
    const raw = localStorage.getItem(key);
    return raw === null ? fallback : JSON.parse(raw) !== false;
  } catch {
    return fallback;
  }
}

function writePref(key: string, value: boolean): void {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* storage can be missing */
  }
}

/** Whether the second sidebar of files is open. */
export function filesSidebarOpen(): boolean {
  return readPref(FILES_OPEN_KEY, true);
}

export function setFilesSidebarOpen(open: boolean): void {
  writePref(FILES_OPEN_KEY, open);
}

/** The step a file is shown at. One a sub job was given by its parent has none: it is there from the first step. */
const stepOf = (job: JobDetail, file: JobDetail["files"][number]): string => file.step || job.graph.start;

/** The files a step wrote, oldest first. */
export const filesOf = (job: JobDetail, step: string): JobDetail["files"] => job.files.filter((f) => stepOf(job, f) === step);

/** The file a step's panel shows: the one the address names if the step wrote it, else the step's newest. */
export function shownFile(job: JobDetail, step: string, asked: string | null): string {
  const mine = filesOf(job, step);
  return mine.find((f) => f.name === asked)?.name ?? mine[mine.length - 1]?.name ?? "";
}

/** A file's text: Markdown as a preview with a toggle, a diff coloured, anything else as it is. `fill` makes it take the room it is given. */
export function fileBody(job: JobDetail, name: string, redraw: () => void): HTMLElement {
  const body = data.file(job.id, name);
  const modeKey = `job:${job.id}:${name}`;
  const md = isMarkdown(name);
  const preview = md && mdMode(modeKey) === "preview";
  if (body.state === "loading") return el("p", { class: "dim", text: "Loading…" });
  if (body.state === "failed") return el("p", { class: "error", text: `Could not load ${name}: ${body.message}` });
  const diff = isDiffFile(name, body.data);
  if (preview && diff) {
    return el("div", { class: "fileview fill md-pane" },
      el("div", { class: "md-bar" }, mdModeBar(modeKey, redraw)),
      diffView(body.data, { focus: "job-file" }));
  }
  if (preview) {
    return el("div", { class: "fileview fill md-pane" },
      el("div", { class: "md-bar" }, mdModeBar(modeKey, redraw)),
      mdPreview(body.data, { focus: "job-file", headerStrip: true }));
  }
  if (md) {
    return el("div", { class: "fileview fill md-pane" },
      el("div", { class: "md-bar" }, mdModeBar(modeKey, redraw)),
      el("pre", { class: "file md-source", tabindex: 0, "data-focus": "job-file", text: body.data }));
  }
  return el("div", { class: "fileview fill" },
    el("pre", { class: "file", tabindex: 0, "data-focus": "job-file", text: body.data }));
}

/** A step's Files tab: what the step wrote, a chip for each file when it wrote more than one, and the open file. */
export function stepFiles(job: JobDetail, step: string, asked: string | null, redraw: () => void): HTMLElement {
  const mine = filesOf(job, step);
  if (!mine.length) {
    return el("p", { class: "dim sp-empty", text: `${step} has not written a file${job.status === "running" && job.step === step ? " yet" : ""}.` });
  }
  const current = shownFile(job, step, asked);
  const chosen = mine.find((f) => f.name === current);
  return el("div", { class: "sp-files" },
    el("div", { class: "sp-filebar" },
      mine.length > 1
        ? el("div", { class: "tabs", role: "group", "aria-label": "Files of this step" }, mine.map((file) => el("button", {
          type: "button", "aria-pressed": String(file.name === current), "data-focus": `stepfile:${file.name}`, text: file.name,
          onclick: () => go(stepHref(job.id, step, { tab: "files", file: file.name, run: askedRun() }), true),
        })))
        : el("span", { class: "mono", text: current }),
      chosen ? el("span", { class: "dim", text: `${chosen.step ? "written" : "given by the parent job"} ${ago(chosen.at)}` }) : null),
    fileBody(job, current, redraw));
}

/** The run the address names, to keep it when the file changes. */
function askedRun(): number | null {
  const route = jobsRoute(location.hash);
  return route.kind === "job" && route.panel?.kind === "step" ? route.panel.run : null;
}

/** The second sidebar: the job's files as a tree from the root, with a close button. A file opens on its step's panel. */
export function jobFilesSidebar(jobId: number, close: () => void): HTMLElement[] {
  const slot = data.detail(jobId);
  const head = el("div", { class: "side2-head" },
    el("span", { class: "side2-title", text: "Files" }),
    el("button", {
      type: "button", class: "side2-close", "aria-label": "Close files", title: "Close files", "data-focus": "files-close", onclick: close,
    }, el("span", { "aria-hidden": "true", text: "×" })));
  if (slot.state === "loading") return [head, el("p", { class: "dim ftree-note", text: "Loading…" })];
  if (slot.state === "failed") return [head, el("p", { class: "error ftree-note", text: slot.message })];
  const job = slot.data;
  if (!job.files.length) return [head, el("p", { class: "dim ftree-note", text: "No step has written a file yet." })];
  const route = jobsRoute(location.hash);
  const panel = route.kind === "job" ? route.panel : null;
  const open = panel?.kind === "step" && panel.tab === "files" ? panel : null;
  const current = open ? shownFile(job, open.step, open.file) : "";
  return [
    head,
    fileTree(job.files.map((file) => ({
      path: file.name,
      current: open !== null && stepOf(job, file) === open.step && file.name === current,
      title: `${file.step ? `Written by ${file.step}` : "Given by the parent job"}, ${ago(file.at)}`,
      focus: `jobfile:${file.name}`,
      onclick: () => go(stepHref(job.id, stepOf(job, file), { tab: "files", file: file.name })),
    })), `job:${job.id}`),
  ];
}
