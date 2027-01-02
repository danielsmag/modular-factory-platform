// What a page asked the API for, and how it stays current.
//
// A page asks for what it shows when it draws (`ask`), and the dashboard calls `refresh` every few seconds while
// the page is open, so a change made elsewhere appears without a reload. A page is redrawn only when what came
// back is different from what it already has, so a scroll position and a selection survive.
import { errorOf, WRITE_HEADERS } from "./api";

export class ApiError extends Error {
  constructor(message: string, readonly problems: string[] = [], readonly status = 0) {
    super(message);
  }
}

/** One thing the page asked for: on its way, here, or refused. */
export type Slot<T> = { state: "loading" } | { state: "ready"; data: T; raw: string } | { state: "failed"; message: string; status: number };

/** One request. `url` is the whole path, such as `/api/v1/agents`. `asText` reads a plain-text answer, such as a file. */
export async function request<T>(method: "GET" | "POST" | "PUT" | "PATCH" | "DELETE", url: string, body?: unknown, asText = false): Promise<T> {
  let res: Response;
  try {
    res = await fetch(url, {
      method,
      cache: "no-store",
      headers: method === "GET" ? {} : WRITE_HEADERS,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError("The platform did not answer.");
  }
  if (asText && res.ok) return (await res.text()) as T;
  const data: unknown = await res.json().catch(() => null);
  if (!res.ok) {
    const { message, problems } = errorOf(data, `${method} ${url} answered ${res.status}`);
    throw new ApiError(message, problems, res.status);
  }
  return data as T;
}

export type Slots = {
  /** Call first in a draw: it says what the draw is for, and how to redraw it. */
  beginDraw(redrawPage: () => void): void;
  ask<T>(key: string, url: string, asText?: boolean): Slot<T>;
  /** Ask again for everything the last draw used. */
  refresh(): void;
  /** Redraw the page that drew last. */
  redraw(): void;
};

/** A set of slots for one family of pages, with its own memory of what they asked for. */
export function createSlots(): Slots {
  const slots = new Map<string, Slot<unknown>>();
  let used = new Map<string, () => Promise<void>>(); // what the last draw used, so the next refresh asks for exactly that
  let redrawPage: () => void = () => {};

  async function fetchInto<T>(key: string, url: string, again: boolean, asText: boolean): Promise<void> {
    const before = slots.get(key) as Slot<T> | undefined;
    try {
      const data = await request<T>("GET", url, undefined, asText);
      const raw = JSON.stringify(data);
      if (before?.state === "ready" && before.raw === raw) return; // nothing new: nothing to redraw
      slots.set(key, { state: "ready", data, raw });
    } catch (error) {
      // A refresh that failed keeps what is on the page, unless what it shows is not there for this user any more.
      if (again && before?.state === "ready" && !(error instanceof ApiError && error.status === 404)) return;
      slots.set(key, { state: "failed", message: error instanceof Error ? error.message : String(error), status: error instanceof ApiError ? error.status : 0 });
    }
    redrawPage();
  }

  return {
    beginDraw(redraw) {
      redrawPage = redraw;
      used = new Map();
    },
    ask<T>(key: string, url: string, asText = false): Slot<T> {
      used.set(key, () => fetchInto<T>(key, url, true, asText));
      const found = slots.get(key) as Slot<T> | undefined;
      if (found) return found;
      const loading: Slot<T> = { state: "loading" };
      slots.set(key, loading);
      void fetchInto<T>(key, url, false, asText);
      return loading;
    },
    refresh() {
      for (const again of used.values()) void again();
    },
    redraw() {
      redrawPage();
    },
  };
}
