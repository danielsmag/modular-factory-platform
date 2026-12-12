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
