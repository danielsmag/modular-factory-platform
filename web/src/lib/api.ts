// What the pages that write to the API share.

// Writes carry this header; the API refuses a write without it, so another site cannot post here.
export const WRITE_HEADERS = { "Content-Type": "application/json", "X-Requested-By": "mfactory" };

/** The running platform's version, from the health check. Empty when it does not answer. */
export async function appVersion(): Promise<string> {
  const res = await fetch("/api/v1/health", { cache: "no-store" });
  if (!res.ok) return "";
  const data: unknown = await res.json();
  if (!data || typeof data !== "object" || !("version" in data)) return "";
  const version = (data as { version: unknown }).version;
  return typeof version === "string" ? version : "";
}

/** The message of an API error body: its `detail`, which is a string or `{ message, problems }`. */
export function errorOf(data: unknown, fallback: string): { message: string; problems: string[] } {
  const detail = data && typeof data === "object" && "detail" in data ? (data as { detail: unknown }).detail : null;
  if (typeof detail === "string") return { message: detail, problems: [] };
  if (detail && typeof detail === "object") {
    const { message, problems } = detail as { message?: unknown; problems?: unknown };
    return {
      message: typeof message === "string" ? message : fallback,
      problems: Array.isArray(problems) ? problems.filter((p): p is string => typeof p === "string") : [],
    };
  }
  return { message: fallback, problems: [] };
}
