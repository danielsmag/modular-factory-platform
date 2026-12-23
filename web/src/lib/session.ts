// Who is signed in, and what to do when the sign-in ends.
import { WRITE_HEADERS, errorOf } from "./api";

export interface User {
  username: string;
  name: string;
  org_admin: boolean;
}

/** `login` is false on a platform without sign-in: nobody is signed in, and everything is open. */
export interface Session {
  login: boolean;
  user: User | null;
}

const AUTH = "/api/v1/auth";

/** The session, or null when the platform needs a sign-in first. Throws while the platform does not answer. */
export async function session(): Promise<Session | null> {
  const res = await fetch(`${AUTH}/me`, { cache: "no-store" });
  if (res.status === 401) return null;
  if (!res.ok) throw new Error(errorOf(await res.json().catch(() => null), `the platform answered ${res.status}`).message);
  return (await res.json()) as Session;
}

export async function signIn(username: string, password: string): Promise<void> {
  const res = await fetch(`${AUTH}/login`, {
    method: "POST",
    headers: WRITE_HEADERS,
    body: JSON.stringify({ username, password }),
  });
  if (!res.ok) throw new Error(errorOf(await res.json().catch(() => null), `the platform answered ${res.status}`).message);
}

export async function signOut(): Promise<void> {
  await fetch(`${AUTH}/logout`, { method: "POST", headers: WRITE_HEADERS });
  location.reload();
}

/** A 401 from any request means the sign-in ended: the page starts again, and shows the sign-in form. */
export function watchSignOut(): void {
  const send = window.fetch.bind(window);
  let reloading = false;
  window.fetch = async (input, init) => {
    const res = await send(input, init);
    const url = input instanceof Request ? input.url : String(input);
    if (res.status === 401 && !url.includes(AUTH) && !reloading) {
      reloading = true;
      location.reload();
    }
    return res;
  };
}
