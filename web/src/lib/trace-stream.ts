// One run's trace as the page reads it: the events so far, and the ones that come while the run goes on.
//
// A run that is going on is read from the API's event stream (server-sent events: each write of the agent arrives as
// it is made, and the browser asks again from where it left off if the connection drops). Where the stream cannot be
// had (the API is not listening to the database, or a proxy in between holds it back), the events are asked for
// again every second instead. A run that has ended is read once. Either way the events end up in `events`, by `seq`:
// an event that was changed in place replaces the one before it.
import type { Run, TraceEvent } from "../views/job-data";

const API = "/api/v1";
const BATCH = 500;
const POLL_MS = 1000;
const RETRY_MS = 3000;

export type StreamState = "connecting" | "live" | "polling" | "ended" | "failed";

export class TraceStream {
  readonly events = new Map<number, TraceEvent>();
  state: StreamState = "connecting";
  error = "";
  private cursor = 0;
  private source: EventSource | null = null;
  private timer: number | undefined;
  private stopped = false;
  private queued = false;

  constructor(readonly jobId: number, public run: Run, private readonly changed: () => void) {}

  private get base(): string {
    return `${API}/jobs/${this.jobId}/runs/${this.run.id}`;
  }

  start(): void {
    if (this.run.status === "running") this.listen();
    else void this.load();
  }

  stop(): void {
    this.stopped = true;
    this.source?.close();
    this.source = null;
    window.clearTimeout(this.timer);
  }

  /** The run as the job's page last read it. A run that was over cannot start again, so only an end is taken from it. */
  adopt(run: Run): void {
    if (this.run.status === "running" && run.status !== "running" && this.state !== "ended") {
      this.run = run;
      this.notify();
    }
  }

  private listen(): void {
    const source = new EventSource(`${this.base}/stream?after=${this.cursor}`);
    this.source = source;
    source.addEventListener("open", () => {
      this.state = "live";
      this.error = "";
      this.notify();
    });
    source.addEventListener("event", (message) => {
      const event = JSON.parse((message as MessageEvent<string>).data) as TraceEvent;
      this.take([event]);
      this.cursor = Math.max(this.cursor, event.rev);
    });
    source.addEventListener("run", (message) => {
      this.run = JSON.parse((message as MessageEvent<string>).data) as Run;
      this.notify();
    });
    source.addEventListener("end", () => {
      source.close();
      this.source = null;
      this.state = "ended";
      this.notify();
    });
    source.addEventListener("failed", () => {
      source.close();
      this.source = null;
      void this.poll();
    });
    source.onerror = () => {
      if (source.readyState === EventSource.CLOSED) {
        this.source = null; // refused: the API cannot stream just now, so ask for the events
        void this.poll();
      } else {
        this.state = "connecting"; // the browser is trying again, from the last event it was given
        this.notify();
      }
    };
  }

  private async poll(): Promise<void> {
    if (this.stopped) return;
    await this.load();
    if (this.stopped || this.state === "ended") return;
    this.timer = window.setTimeout(() => void this.poll(), this.state === "failed" ? RETRY_MS : POLL_MS);
  }

  /** Read what is stored after the cursor, a batch at a time. */
  private async load(): Promise<void> {
    try {
      for (;;) {
        const res = await fetch(`${this.base}/events?after=${this.cursor}&limit=${BATCH}`, { cache: "no-store" });
        if (!res.ok) throw new Error(`The platform answered ${res.status}.`);
        const body = (await res.json()) as { run: Run; events: TraceEvent[]; cursor: number };
        this.take(body.events);
        this.run = body.run;
        this.cursor = body.cursor;
        if (body.events.length < BATCH) break;
      }
      this.state = this.run.status === "running" ? "polling" : "ended";
      this.error = "";
    } catch (error) {
      this.error = error instanceof Error ? error.message : String(error);
      this.state = "failed";
    }
    this.notify();
  }

  private take(events: readonly TraceEvent[]): void {
    for (const event of events) this.events.set(event.seq, event);
    this.notify();
  }

  /** Tell the page, at most once a frame: a burst of events is one redraw, and a hidden tab draws nothing. */
  private notify(): void {
    if (this.queued || this.stopped) return;
    this.queued = true;
    requestAnimationFrame(() => {
      this.queued = false;
      if (!this.stopped) this.changed();
    });
  }
}
