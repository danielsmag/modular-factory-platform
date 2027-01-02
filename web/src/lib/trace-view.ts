// An agent's work as a timeline, live: its words as it writes them, and each thing it did in a box that opens and closes.
//
// A `TraceView` owns its elements for as long as its run is on the page, and the page puts the same elements back after
// each redraw. A new event is patched into the timeline by its key, so what the reader has open, where they have
// scrolled, and the text they have selected all survive a stream of changes. A page redraw that moves the element loses
// none of it either: the scroll comes back by `data-scroll-key`, and a view that follows the work scrolls to its end.
//
// What the agent did is grouped as a coding agent's panel groups it: runs of reads and searches become one box
// ("Explored 3 files, 2 searches"), a command is a card with its output, an edit shows what changed, and the words in
// between are text. The raw log is the same events as plain lines, to copy or keep.
import { el } from "./dom";
import { renderDiff } from "./diff";
import { ago, between, clockTime, elapsed, tokensShort, usd } from "./format";
import { renderMarkdown } from "./markdown";
import { TraceStream } from "./trace-stream";
import type { Run, TraceEvent } from "../views/job-data";

// ---- the events as items ----
type ToolStatus = "running" | "ok" | "error";
type Call = { seq: number; rev: number; name: string; args: Record<string, unknown>; status: ToolStatus; output: string; seconds: number };

type TextItem = { key: string; kind: "text"; text: string; done: boolean; revs: string };
type ExploreItem = { key: string; kind: "explore"; calls: Call[]; revs: string };
type CallItem = { key: string; kind: "shell" | "edit" | "tool"; call: Call; revs: string };
type NoteItem = { key: string; kind: "note" | "error"; text: string; revs: string };
type Item = TextItem | ExploreItem | CallItem | NoteItem;

const EXPLORE = new Set(["list_files", "read_file", "search", "diff"]);
const EDIT = new Set(["write_file", "edit_file", "delete_file"]);

const str = (value: unknown): string => (typeof value === "string" ? value : value === undefined || value === null ? "" : String(value));

function callOf(event: TraceEvent): Call {
  const d = event.data;
  const status = d.status === "ok" || d.status === "error" ? d.status : "running";
  return {
    seq: event.seq,
    rev: event.rev,
    name: str(d.name),
    args: d.args && typeof d.args === "object" ? (d.args as Record<string, unknown>) : {},
    status,
    output: str(d.output),
    seconds: Number(d.seconds) || 0,
  };
}

/** The events, in the order they happened, as the items the timeline shows. */
export function itemsOf(events: readonly TraceEvent[]): Item[] {
  const items: Item[] = [];
  for (const event of events) {
    if (event.kind === "text") {
      items.push({ key: `t${event.seq}`, kind: "text", text: str(event.data.text), done: event.data.done === true, revs: String(event.rev) });
    } else if (event.kind === "note" || event.kind === "error") {
      items.push({ key: `${event.kind[0]}${event.seq}`, kind: event.kind, text: str(event.data.text), revs: String(event.rev) });
    } else {
      const call = callOf(event);
      const last = items[items.length - 1];
      if (EXPLORE.has(call.name)) {
        if (last?.kind === "explore") {
          last.calls.push(call);
          last.revs += `,${call.rev}`;
        } else items.push({ key: `g${event.seq}`, kind: "explore", calls: [call], revs: String(call.rev) });
      } else {
        items.push({ key: `c${event.seq}`, kind: call.name === "run" ? "shell" : EDIT.has(call.name) ? "edit" : "tool", call, revs: String(call.rev) });
      }
    }
  }
  return items;
}

const running = (item: Item): boolean =>
  item.kind === "explore" ? item.calls.some((c) => c.status === "running") : item.kind === "shell" || item.kind === "edit" || item.kind === "tool" ? item.call.status === "running" : false;

// ---- words for what was done ----
function clip(text: string, max: number): string {
  const line = text.split("\n")[0].trim();
  return line.length <= max ? line : `${line.slice(0, max - 1)}…`;
}

function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

function exploreTitle(calls: readonly Call[], live: boolean): string {
  const files = calls.filter((c) => c.name === "read_file").length;
  const searches = calls.length - files;
  const parts = [files ? plural(files, "file") : "", searches ? plural(searches, "search").replace("searchs", "searches") : ""].filter(Boolean);
  return `${live ? "Exploring" : "Explored"} ${parts.join(", ")}`;
}

function exploreRow(call: Call): { verb: string; label: string } {
  const path = str(call.args.path) || ".";
  switch (call.name) {
    case "read_file": {
      const from = call.args.start_line, to = call.args.end_line;
      return { verb: "Read", label: from || to ? `${path}  L${str(from) || 1}-${str(to) || 200}` : path };
    }
    case "list_files": return { verb: "Listed", label: path };
    case "search": return { verb: "Searched", label: `${clip(str(call.args.pattern), 60)}${path !== "." ? `  in ${path}` : ""}` };
    default: return { verb: "Checked", label: "what has changed" };
  }
}

/** A command's exit, read from the answer the `run` tool gives: `exit code 0` and then what it printed. */
function shellResult(call: Call): { code: string; output: string; failed: boolean } {
  const found = /^exit code (\S+)\n?/.exec(call.output);
  if (found) return { code: found[1], output: call.output.slice(found[0].length), failed: found[1] !== "0" };
  if (/^ran out of time/.test(call.output)) return { code: "timed out", output: call.output.replace(/^[^\n]*\n?/, ""), failed: true };
  return { code: "", output: call.output, failed: call.status === "error" || /^error:/.test(call.output) };
}

function editSummary(call: Call): { verb: string; target: string; added: number; removed: number } {
  const target = str(call.args.path);
  const count = (text: string): number => (text ? text.split("\n").length : 0);
  if (call.name === "delete_file") return { verb: "Deleted", target, added: 0, removed: 0 };
  if (call.name === "write_file") return { verb: "Wrote", target, added: count(str(call.args.content)), removed: 0 };
  return { verb: "Edited", target, added: count(str(call.args.new_text)), removed: count(str(call.args.old_text)) };
}

function editedLines(call: Call): HTMLElement | null {
  if (call.name === "edit_file") {
    const path = str(call.args.path);
    const lines = str(call.args.old_text).split("\n").map((l) => `-${l}`).concat(str(call.args.new_text).split("\n").map((l) => `+${l}`));
    return renderDiff([`--- a/${path}`, `+++ b/${path}`, "@@", ...lines].join("\n"));
  }
  if (call.name === "write_file") return el("pre", { class: "tr-code", text: str(call.args.content) });
  return null;
}

const failedCall = (call: Call): boolean => call.status === "error" || (call.name === "run" && shellResult(call).failed) || (call.status === "ok" && /^error:/.test(call.output));

function statusMark(status: ToolStatus, failed: boolean): HTMLElement {
  if (status === "running") return el("span", { class: "tr-spin", role: "img", "aria-label": "Running" });
  return failed ? el("span", { class: "tr-mark bad", role: "img", "aria-label": "Failed", text: "✕" }) : el("span", { class: "tr-mark good", role: "img", "aria-label": "Done", text: "✓" });
}

/** The raw log: each event as lines, with the time it was made. */
export function rawLog(events: readonly TraceEvent[]): string {
  const out: string[] = [];
  const indent = (text: string): string => text.split("\n").map((l) => `    ${l}`).join("\n");
  for (const event of events) {
    const at = clockTime(event.at);
    if (event.kind === "text") out.push(`${at}  model\n${indent(str(event.data.text))}`);
    else if (event.kind === "tool") {
      const call = callOf(event);
      const state = call.status === "running" ? "running…" : `${call.status} in ${call.seconds.toFixed(1)}s`;
      out.push(`${at}  tool ${call.name} ${JSON.stringify(call.args)}  [${state}]${call.output ? `\n${indent(call.output)}` : ""}`);
    } else out.push(`${at}  ${event.kind}  ${str(event.data.text)}`);
  }
  return out.join("\n");
}

type Mounted = { item: Item; node: HTMLElement; sig: string; words?: Text };
type Bulk = "open" | "closed" | null;
const NEAR_END = 32; // pixels from the end that still count as at the end

export class TraceView {
  readonly root: HTMLElement;
  private readonly stream: TraceStream;
  private readonly scroller: HTMLElement;
  private readonly feed: HTMLElement;
  private readonly raw: HTMLElement;
  private readonly state: HTMLElement;
  private readonly modes: HTMLElement;
  private readonly bulkBar: HTMLElement;
  private readonly rawBar: HTMLElement;
  private readonly jump: HTMLButtonElement;
  private readonly mounted = new Map<string, Mounted>();
  private readonly explicit = new Map<string, boolean>(); // what the reader opened or closed, by item key
  private bulk: Bulk = null;
  private mode: "timeline" | "raw" = "timeline";
  private following: boolean;
  private intent = false; // the reader is scrolling by hand
  private shown = "";

  constructor(readonly jobId: number, run: Run) {
    this.following = run.status === "running";
    this.stream = new TraceStream(jobId, run, () => this.patch());
    this.feed = el("div", { class: "feed trace-feed" });
    this.raw = el("pre", { class: "trace-raw", tabindex: 0, hidden: true });
    this.scroller = el("div", { class: "trace-scroll", "data-scroll-key": `trace:${jobId}:${run.id}` }, this.feed, this.raw);
    this.state = el("span", { class: "trace-state", role: "status" });
    this.modes = el("div", { class: "tabs trace-modes", role: "group", "aria-label": "Trace view" },
      this.modeButton("timeline", "Timeline"), this.modeButton("raw", "Raw log"));
    this.bulkBar = el("div", { class: "trace-tools" },
      el("button", { type: "button", class: "btn", "data-focus": "trace-expand", text: "Expand all", onclick: () => this.setBulk("open") }),
      el("button", { type: "button", class: "btn", "data-focus": "trace-collapse", text: "Collapse all", onclick: () => this.setBulk("closed") }));
    this.rawBar = el("div", { class: "trace-tools", hidden: true },
      el("button", { type: "button", class: "btn", "data-focus": "trace-copy", text: "Copy", onclick: (ev: Event) => void this.copy(ev.currentTarget as HTMLElement) }),
      el("button", { type: "button", class: "btn", "data-focus": "trace-download", text: "Download", onclick: () => this.download() }));
    this.jump = el("button", { type: "button", class: "trace-jump", hidden: true, "data-focus": "trace-jump", text: "Jump to latest ↓", onclick: () => this.follow() });
    this.root = el("div", { class: "trace" },
      el("div", { class: "trace-bar" }, this.state, this.modes, el("span", { class: "trace-gap" }), this.bulkBar, this.rawBar),
      this.scroller, this.jump);
    this.watchScrolling();
    this.stream.start();
    this.patch();
  }

  get runId(): number {
    return this.stream.run.id;
  }

  /** Called as the page is drawn: it tells the view what the page knows of the run, and puts the scroll where it belongs. */
  sync(run: Run): void {
    this.stream.adopt(run);
    requestAnimationFrame(() => this.settle());
  }

  dispose(): void {
    this.stream.stop();
  }

  // ---- the reader ----
  private modeButton(mode: "timeline" | "raw", label: string): HTMLElement {
    return el("button", { type: "button", "aria-pressed": String(this.mode === mode), "data-focus": `trace-mode:${mode}`, text: label, onclick: () => this.setMode(mode) });
  }

  private setMode(mode: "timeline" | "raw"): void {
    this.mode = mode;
    this.shown = "";
    this.modes.querySelectorAll("button").forEach((b, at) => b.setAttribute("aria-pressed", String((at === 0) === (mode === "timeline"))));
    this.feed.hidden = mode === "raw";
    this.raw.hidden = mode === "timeline";
    this.bulkBar.hidden = mode === "raw";
    this.rawBar.hidden = mode === "timeline";
    this.patch();
  }

  private setBulk(bulk: Bulk): void {
    this.bulk = bulk;
    this.explicit.clear();
    this.patch();
  }

  /** Whether an item's box is open: what the reader chose, else all or none if they asked for that, else while it works. */
  private isOpen(key: string, working: boolean, nested = false): boolean {
    const chose = this.explicit.get(key);
    if (chose !== undefined) return chose;
    if (this.bulk) return this.bulk === "open";
    return nested ? false : working;
  }

  private toggle(key: string, now: boolean): void {
    this.explicit.set(key, !now);
    this.patch();
  }

  private async copy(button: HTMLElement): Promise<void> {
    try {
      await navigator.clipboard.writeText(this.raw.textContent ?? "");
      button.textContent = "Copied";
    } catch {
      button.textContent = "Not copied";
    }
    setTimeout(() => {
      button.textContent = "Copy";
    }, 1500);
  }

  private download(): void {
    const link = el("a", { href: URL.createObjectURL(new Blob([this.raw.textContent ?? ""], { type: "text/plain" })), download: `job-${this.jobId}-run-${this.runId}.log` });
    link.click();
    setTimeout(() => URL.revokeObjectURL(link.getAttribute("href") ?? ""), 1000);
  }

  // ---- following the work ----
  private atEnd(): boolean {
    return this.scroller.scrollHeight - this.scroller.scrollTop - this.scroller.clientHeight <= NEAR_END;
  }

  private watchScrolling(): void {
    // Only the reader's own scrolling stops the following: moving the element in the page resets its scroll, and must not.
    const byHand = (): void => {
      this.intent = true;
      requestAnimationFrame(() => requestAnimationFrame(() => {
        this.intent = false;
      }));
    };
    for (const type of ["wheel", "touchmove", "pointerdown", "keydown"]) this.scroller.addEventListener(type, byHand, { passive: true });
    this.scroller.addEventListener("scroll", () => {
      if (this.atEnd()) this.following = true;
      else if (this.intent) this.following = false;
      this.jump.hidden = this.following || this.stream.run.status !== "running";
    }, { passive: true });
  }

  private follow(): void {
    this.following = true;
    this.settle();
  }

  /** Scroll to the end when following. */
  settle(): void {
    if (this.following && this.root.isConnected) this.scroller.scrollTop = this.scroller.scrollHeight;
    this.jump.hidden = this.following || this.stream.run.status !== "running";
  }

  // ---- drawing ----
  private patch(): void {
    this.paintState();
    const events = [...this.stream.events.values()].sort((a, b) => a.seq - b.seq);
    if (this.mode === "raw") {
      const text = rawLog(events);
      if (text !== this.shown) {
        this.shown = text;
        this.raw.textContent = text || "Nothing yet.";
      }
    } else {
      this.patchFeed(itemsOf(events));
    }
    this.settle();
  }

  private patchFeed(items: Item[]): void {
    const seen = new Set<string>();
    items.forEach((item, at) => {
      seen.add(item.key);
      const open = item.kind === "text" || item.kind === "note" || item.kind === "error" ? false : this.isOpen(item.key, running(item));
      const sig = `${item.revs}|${open}|${this.bulk}|${item.kind === "explore" ? [...this.explicit.keys()].filter((k) => k.startsWith(`${item.key}/`)).map((k) => `${k}${this.explicit.get(k)}`).join() : ""}`;
      let mounted = this.mounted.get(item.key);
      if (!mounted) {
        mounted = this.make(item, open, sig);
        this.mounted.set(item.key, mounted);
      } else if (mounted.sig !== sig) {
        this.update(mounted, item, open, sig);
      }
      const wanted = this.feed.children[at];
      if (wanted !== mounted.node) this.feed.insertBefore(mounted.node, wanted ?? null);
    });
    for (const [key, mounted] of this.mounted) {
      if (!seen.has(key)) {
        mounted.node.remove();
        this.mounted.delete(key);
      }
    }
    if (!items.length && !this.feed.firstChild) this.feed.append(el("p", { class: "dim trace-empty", text: this.emptyText() }));
    else if (items.length) this.feed.querySelector(":scope > .trace-empty")?.remove();
  }

  private update(mounted: Mounted, item: Item, open: boolean, sig: string): void {
    if (item.kind === "text" && !item.done && mounted.words) {
      mounted.words.nodeValue = item.text; // the words so far: no new element, so a selection in them stays
      mounted.item = item;
      mounted.sig = sig;
      return;
    }
    const fresh = this.make(item, open, sig);
    mounted.node.replaceWith(fresh.node);
    Object.assign(mounted, fresh);
  }

  private make(item: Item, open: boolean, sig: string): Mounted {
    switch (item.kind) {
      case "text": return this.text(item, sig);
      case "explore": return { item, sig, node: this.explore(item, open) };
      case "shell": return { item, sig, node: this.shell(item, open) };
      case "edit": return { item, sig, node: this.edit(item, open) };
      case "tool": return { item, sig, node: this.tool(item, open) };
      default: return { item, sig, node: el("div", { class: `tr-note${item.kind === "error" ? " bad" : ""}`, role: item.kind === "error" ? "alert" : null },
        el("span", { class: "tr-note-icon", "aria-hidden": "true", text: item.kind === "error" ? "✕" : "●" }), el("span", { text: item.text })) };
    }
  }

  private text(item: TextItem, sig: string): Mounted {
    if (item.done) {
      const body = el("div", { class: "tr-md md" }, renderMarkdown(item.text, el));
      return { item, sig, node: el("div", { class: "tr-text" }, body) };
    }
    const words = document.createTextNode(item.text);
    return { item, sig, words, node: el("div", { class: "tr-text live" }, el("p", { class: "feed-text" }, words, el("span", { class: "tr-caret", "aria-hidden": "true" }))) };
  }

  /** A box's head: a button that opens and closes it. */
  private head(key: string, open: boolean, cls: string, ...kids: (Node | string | null)[]): HTMLElement {
    return el("button", { type: "button", class: cls, "aria-expanded": String(open), "data-focus": `tr:${key}`, onclick: () => this.toggle(key, open) }, ...kids);
  }

  private explore(item: ExploreItem, open: boolean): HTMLElement {
    const live = running(item);
    const head = this.head(item.key, open, "explore", el("span", { class: "chev small", "aria-hidden": "true" }), el("span", { text: exploreTitle(item.calls, live) }), live ? el("span", { class: "tr-spin", role: "img", "aria-label": "Running" }) : null);
    const wrap = el("div", { class: `explore-wrap tr-box${open ? " open" : ""}` }, head);
    if (open) {
      wrap.append(el("div", { class: "explore-list" }, item.calls.map((call) => {
        const key = `${item.key}/${call.seq}`;
        const row = exploreRow(call);
        const rowOpen = this.isOpen(key, false, true);
        const label = [el("span", { class: "act-verb", text: row.verb }), el("span", { class: "act-label", text: row.label }), statusMarkSmall(call)];
        return el("div", { class: `act-wrap${rowOpen ? " open" : ""}` },
          this.rowHead(key, rowOpen, call.output !== "", label),
          rowOpen && call.output ? el("pre", { class: "ev-out", text: call.output }) : null);
      })));
    }
    return wrap;
  }

  private rowHead(key: string, open: boolean, expandable: boolean, kids: Node[]): HTMLElement {
    if (!expandable) return el("div", { class: "act" }, el("span", { class: "chev-space" }), ...kids);
    return el("button", { type: "button", class: "act", "aria-expanded": String(open), "data-focus": `tr:${key}`, onclick: () => this.toggle(key, open) },
      el("span", { class: "chev-space", "aria-hidden": "true" }, el("span", { class: "chev small" })), ...kids);
  }

  private card(item: CallItem, open: boolean, cls: string, icon: string, title: string, label: string, failed: boolean, body: () => (Node | null)[]): HTMLElement {
    const call = item.call;
    const head = this.head(item.key, open, "sh-head", el("span", { class: "sh-icon", "aria-hidden": "true", text: icon }), el("span", { class: "sh-title", text: title }),
      el("span", { class: "sh-progs", text: label }), el("span", { class: "tr-meta" }, call.status === "running" ? null : el("span", { class: "dim", text: call.seconds ? elapsedShort(call.seconds) : "" }), statusMark(call.status, failed)));
    return el("div", { class: `sh tr-box ${cls}${open ? " open" : ""}${failed ? " failed" : ""}` }, head, open ? el("div", { class: "sh-body" }, ...body()) : null);
  }

  private shell(item: CallItem, open: boolean): HTMLElement {
    const call = item.call;
    const command = str(call.args.command);
    const result = shellResult(call);
    return this.card(item, open, "sh-run", ">_", result.code && call.status !== "running" ? `Ran command (exit ${result.code})` : call.status === "running" ? "Running command" : "Ran command", clip(command, 90), failedCall(call), () => [
      el("pre", { class: "sh-cmd" }, el("span", { class: "sh-prompt", text: "$ " }), command),
      result.output.trim() ? el("pre", { class: "sh-out", text: result.output }) : call.status === "running" ? el("p", { class: "dim", text: "No output yet." }) : null,
    ]);
  }

  private edit(item: CallItem, open: boolean): HTMLElement {
    const call = item.call;
    const sum = editSummary(call);
    const counts = sum.added || sum.removed ? ` +${sum.added} −${sum.removed}` : "";
    return this.card(item, open, "sh-edit", "±", sum.verb, `${sum.target}${counts}`, failedCall(call), () => [
      editedLines(call),
      call.output && failedCall(call) ? el("pre", { class: "sh-out", text: call.output }) : null,
    ]);
  }

  private tool(item: CallItem, open: boolean): HTMLElement {
    const call = item.call;
    const args = Object.keys(call.args).length ? JSON.stringify(call.args, null, 2) : "";
    return this.card(item, open, "sh-tool", "·", "Used", call.name, failedCall(call), () => [
      args ? el("pre", { class: "sh-meta", text: args }) : null,
      call.output ? el("pre", { class: "sh-out", text: call.output }) : call.status === "running" ? el("p", { class: "dim", text: "Waiting for its answer…" }) : null,
    ]);
  }

  /** What an empty trace says: that it is early, that retention took the details, or that nothing was recorded. */
  private emptyText(): string {
    const run = this.stream.run;
    if (run.status === "running") return "Waiting for the agent's first move…";
    if (run.events_removed_at) return `Details removed ${ago(run.events_removed_at)}: the platform keeps what a run did for a set number of days ([trace] keep_days). The run's tokens and cost stay.`;
    return "Nothing was recorded for this run.";
  }

  /** The line above the timeline: whether the run is live, how long it took, how it ended. */
  private paintState(): void {
    const run = this.stream.run;
    const note = this.stream.state === "polling" ? " (polling)" : this.stream.state === "connecting" ? " (connecting…)" : "";
    const since = (stamp: string, kind: string): HTMLElement => el("span", { "data-age": stamp, "data-age-kind": kind, text: kind === "ago" ? ago(stamp) : between(stamp, null) });
    let kids: (Node | string)[];
    if (run.status === "running") kids = [el("i", { class: "live-dot", "aria-hidden": "true" }), el("strong", { text: "Live" }), note, " · ", since(run.started_at, "clock")];
    else {
      const how = { succeeded: "Succeeded", failed: "Failed", dropped: "Result dropped" }[run.status];
      kids = [el("strong", { class: run.status === "succeeded" ? "good" : "bad", text: how }), ` · ${between(run.started_at, run.ended_at)}`];
      if (run.ended_at) kids.push(" · ended ", since(run.ended_at, "ago"));
    }
    const spent = run.usage ? run.usage.input_tokens + run.usage.output_tokens : 0;
    if (spent) kids.push(` · ${tokensShort(spent)} tokens`);
    if (run.cost_usd !== null && run.cost_usd !== undefined) kids.push(el("span", { title: "Estimated from the model's list price", text: ` · ~${usd(run.cost_usd)}` }));
    if (this.stream.state === "failed") kids.push(` · ${this.stream.error}`);
    this.state.replaceChildren(...kids);
  }
}

function statusMarkSmall(call: Call): HTMLElement {
  return el("span", { class: "tr-meta" }, statusMark(call.status, failedCall(call)));
}

function elapsedShort(seconds: number): string {
  return seconds < 1 ? "<1s" : elapsed(seconds);
}

// ---- the views of the runs on the page ----
const views = new Map<string, TraceView>();

const used = new Set<string>();

/** Draw a page: the views it asks for stay, and the rest (a panel that closed, a run no longer shown) stop reading. */
export function drawTraces<T>(draw: () => T): T {
  used.clear();
  const drawn = draw();
  keepTraces([...used]);
  return drawn;
}

/** The view of a run: made once, then the same one while the run is on the page. */
export function traceView(jobId: number, run: Run): TraceView {
  const key = `${jobId}:${run.id}`;
  used.add(key);
  let view = views.get(key);
  if (!view) {
    view = new TraceView(jobId, run);
    views.set(key, view);
  }
  view.sync(run);
  return view;
}

/** Stop every trace but the ones named: a panel that is closed, or a run that is no longer the one shown, reads no more. */
export function keepTraces(keep: readonly string[]): void {
  for (const [key, view] of views) {
    if (!keep.includes(key)) {
      view.dispose();
      views.delete(key);
    }
  }
}

export const traceKey = (jobId: number, runId: number): string => `${jobId}:${runId}`;

// Leaving the Jobs pages ends every trace.
window.addEventListener("hashchange", () => {
  if (!location.hash.startsWith("#/jobs/")) keepTraces([]);
});
