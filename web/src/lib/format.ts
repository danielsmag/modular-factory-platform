// How the agents and evals pages word times, durations and shares. The wording of `ago` is the dashboard's.

/** "just now", "5m ago", "3h ago", "2d ago". "-" for a missing or unreadable time. */
export function ago(stamp: string | null | undefined): string {
  const t = stamp ? Date.parse(stamp) : Number.NaN;
  if (Number.isNaN(t)) return "-";
  const s = Math.max(0, (Date.now() - t) / 1000);
  if (s < 90) return "just now";
  if (s < 5400) return `${Math.round(s / 60)}m ago`;
  if (s < 129600) return `${Math.round(s / 3600)}h ago`;
  return `${Math.round(s / 86400)}d ago`;
}

/** A moment as the reader's own date and time, for a tooltip. */
export function when(stamp: string | null | undefined): string {
  const t = stamp ? Date.parse(stamp) : Number.NaN;
  return Number.isNaN(t) ? "" : new Date(t).toLocaleString();
}

/** Creation date and time in the reader's locale: "28 Dec 2026, 20:36". "-" when missing. */
export function stamp(value: string | null | undefined): string {
  const t = value ? Date.parse(value) : Number.NaN;
  if (Number.isNaN(t)) return "-";
  return new Date(t).toLocaleString(undefined, {
    year: "numeric", month: "short", day: "numeric", hour: "2-digit", minute: "2-digit",
  });
}

/** Time filters offered on the Job desk and the Jobs page. "" is every job. */
export const TIME_RANGES: { value: string; text: string }[] = [
  { value: "today", text: "today" },
  { value: "7", text: "last 7 days" },
  { value: "30", text: "last 30 days" },
  { value: "90", text: "last 90 days" },
];

/** Whether `created` falls in the chosen range. An empty range keeps every stamp. */
export function inTimeRange(created: string, range: string): boolean {
  if (!range) return true;
  const t = Date.parse(created);
  if (Number.isNaN(t)) return false;
  if (range === "today") {
    const midnight = new Date();
    midnight.setHours(0, 0, 0, 0);
    return t >= midnight.getTime();
  }
  const days = Number(range);
  return Number.isFinite(days) && t >= Date.now() - days * 86400000;
}

/** "3.1s", "2m 05s". */
export function seconds(n: number): string {
  if (!Number.isFinite(n)) return "-";
  if (n < 60) return `${n.toFixed(1)}s`;
  return `${Math.floor(n / 60)}m ${String(Math.round(n % 60)).padStart(2, "0")}s`;
}

/** 0.75 as "75%". */
export function percent(rate: number): string {
  return `${Math.round(rate * 100)}%`;
}

/** A version as the pages show it: "v0.24.0" for a release, and "dev" as it is for a local build. */
export function versionLabel(version: string): string {
  return /^\d/.test(version) ? `v${version}` : version;
}

export function shortHash(hash: string): string {
  return hash.slice(0, 8);
}

export function plural(n: number, word: string): string {
  return `${n} ${word}${n === 1 ? "" : "s"}`;
}

/** "12s", "2m 05s", "1h 05m": a duration to the second, for runs and steps. */
export function elapsed(totalSeconds: number): string {
  if (!Number.isFinite(totalSeconds) || totalSeconds < 0) return "-";
  const s = Math.round(totalSeconds);
  if (s < 60) return `${s}s`;
  if (s < 3600) return `${Math.floor(s / 60)}m ${String(s % 60).padStart(2, "0")}s`;
  return `${Math.floor(s / 3600)}h ${String(Math.floor((s % 3600) / 60)).padStart(2, "0")}m`;
}

/** The time between two stamps, as `elapsed`. An open end is now. "-" when the start is missing. */
export function between(start: string | null | undefined, end: string | null | undefined): string {
  const from = start ? Date.parse(start) : Number.NaN;
  if (Number.isNaN(from)) return "-";
  const to = end ? Date.parse(end) : Date.now();
  return Number.isNaN(to) ? "-" : elapsed((to - from) / 1000);
}

/** 1234 as "1.2k", 48000 as "48k". */
export function tokensShort(n: number): string {
  return n >= 10000 ? `${Math.round(n / 1000)}k` : n >= 1000 ? `${(n / 1000).toFixed(1)}k` : String(n);
}

/** Dollars for an estimated cost, with the digits a small amount needs: $0.0032, $0.041, $1.20. */
export function usd(n: number): string {
  if (n <= 0) return "$0";
  if (n < 0.0001) return "<$0.0001";
  return `$${n.toFixed(n < 0.01 ? 4 : n < 1 ? 3 : 2)}`;
}

/** A time of day to the millisecond, for the raw log. */
export function clockTime(stamp: string): string {
  const t = Date.parse(stamp);
  if (Number.isNaN(t)) return "";
  const d = new Date(t);
  const two = (n: number): string => String(n).padStart(2, "0");
  return `${two(d.getHours())}:${two(d.getMinutes())}:${two(d.getSeconds())}.${String(d.getMilliseconds()).padStart(3, "0")}`;
}
