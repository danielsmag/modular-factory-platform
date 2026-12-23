// What the Users, Teams and Account pages share: their calls to the API, and the data they load.
import { WRITE_HEADERS, errorOf } from "../lib/api";
import { el } from "../lib/dom";

export type Person = {
  username: string;
  name: string;
  org_admin: boolean;
  active: boolean;
  teams: Record<string, boolean>;
  accounts: Record<string, string>;
};

export const PROVIDERS = [
  { key: "github", label: "GitHub username", help: "Without the @" },
  { key: "jira", label: "Jira account id", help: "In the address of your Jira profile, after /people/" },
  { key: "slack", label: "Slack member id", help: "Profile, the three dots, Copy member ID" },
];

export async function call(method: string, path: string, body?: unknown): Promise<unknown> {
  const res = await fetch("/api/v1" + path, {
    method,
    cache: "no-store",
    headers: method === "GET" ? {} : WRITE_HEADERS,
    body: body === undefined ? undefined : JSON.stringify(body),
  });
  if (res.status === 204) return null;
  const data: unknown = await res.json().catch(() => null);
  if (!res.ok) throw new Error(errorOf(data, `${method} ${path} answered ${res.status}`).message);
  return data;
}

export const messageOf = (error: unknown): string => (error instanceof Error ? error.message : String(error));

/** One page's data: loaded when first shown, again after each change, and dropped when the reader leaves. */
export class Loaded<T> {
  data: T | null = null;
  error = "";
  notice = "";
  private loading = false;
  redraw: () => void = () => {};

  constructor(private readonly path: string) {}

  ensure(redraw: () => void): void {
    this.redraw = redraw;
    if (!this.data && !this.loading && !this.error) void this.load();
  }

  async load(): Promise<void> {
    this.loading = true;
    try {
      this.data = (await call("GET", this.path)) as T;
      this.error = "";
    } catch (error) {
      this.error = messageOf(error);
    } finally {
      this.loading = false;
      this.redraw();
    }
  }

  /** Send a change, say how it went, and read the data again. Returns whether it was made. */
  async change(done: string, method: string, path: string, body?: unknown): Promise<boolean> {
    try {
      await call(method, path, body);
      this.notice = done;
      this.error = "";
      await this.load();
      return true;
    } catch (error) {
      this.notice = "";
      this.error = messageOf(error);
      this.redraw();
      return false;
    }
  }

  reset(): void {
    this.data = null;
    this.error = "";
    this.notice = "";
  }

  /** The page's head, its messages, and "Loading…" until there is data. */
  page(title: string, sub: string, action: HTMLElement | null, body: (data: T) => (HTMLElement | null)[]): HTMLElement[] {
    return [
      el("div", { class: "head" }, el("div", {}, el("h2", { text: title }), el("p", { class: "sub", text: sub })), action),
      this.error ? el("p", { class: "error", role: "alert", text: this.error }) : null,
      this.notice ? el("p", { class: "good", role: "status", text: this.notice }) : null,
      this.data ? body(this.data) : this.error ? null : el("p", { class: "dim", text: "Loading…" }),
    ].flat().filter((node): node is HTMLElement => node !== null);
  }
}

export function check(label: string, on: boolean, set: (on: boolean) => void, disabled = false): HTMLElement {
  return el("label", { class: "check-field" },
    el("input", { type: "checkbox", checked: on, disabled, onchange: (e: Event) => set((e.target as HTMLInputElement).checked) }),
    " " + label);
}

export function formPanel(title: string, fields: (HTMLElement | null)[], save: () => void, cancel?: () => void, saveText = "Save"): HTMLElement {
  return el("form", { class: "panel conn-form", onsubmit: (e: Event) => { e.preventDefault(); save(); } },
    el("div", { class: "head" }, el("h3", { text: title })),
    el("div", { class: "conn-grid" }, fields),
    el("div", { class: "conn-actions" },
      el("button", { type: "submit", class: "btn primary", text: saveText }),
      cancel ? el("button", { type: "button", class: "btn", onclick: cancel, text: "Cancel" }) : null));
}
