import { memo, useEffect, useState } from "react";
import { Login } from "./components/Login";
import { Sidebar } from "./components/Sidebar";
import { Topbar } from "./components/Topbar";
import { startPlannerChat } from "./views/planner-chat";
import { session, watchSignOut, type Session, type User } from "./lib/session";

function ShellView({ user }: { user: User | null }) {
  return (
    <>
      <div className="app">
        <Sidebar user={user} />
        {/* The Pipelines view's files sidebar; the legacy renderer fills it and shows it. */}
        <aside className="side2" id="side2" aria-label="Files" hidden />
        <div className="shell">
          <Topbar user={user} />
          <main className="page" id="view" aria-live="off" />
          <footer>
            <span id="foot-left" />
            <span id="foot-right" />
          </footer>
        </div>
        {/* The chat with the planner, beside any page; planner-chat.ts fills it and shows it. */}
        <aside className="planner-panel" id="planner-panel" aria-label="Planner" hidden />
      </div>
      <div id="layer" />
    </>
  );
}

// The shell is static, so React renders it once and never touches it again.
const Shell = memo(ShellView);

function Dashboard({ user }: { user: User | null }) {
  useEffect(() => {
    // The views are the legacy imperative renderer (src/legacy/dashboard.ts). It looks nodes up by id, so it
    // starts only after the shell is in the document.
    let cancelled = false;
    void import("./legacy/dashboard").then((legacy) => {
      if (!cancelled) legacy.start(user);
    });
    const stopChat = startPlannerChat();
    return () => {
      cancelled = true;
      stopChat();
    };
  }, [user]);
  return <Shell user={user} />;
}

/** The dashboard, or the sign-in form on a platform that needs a user. */
export function App() {
  // undefined: not asked yet. null: a sign-in is needed.
  const [found, setFound] = useState<Session | null | undefined>(undefined);
  useEffect(() => {
    let timer = 0;
    const ask = () => {
      session().then(
        (answer) => {
          if (answer?.user) watchSignOut();
          setFound(answer);
        },
        // The platform does not answer, as while it starts: ask again.
        () => {
          timer = window.setTimeout(ask, 2000);
        },
      );
    };
    ask();
    return () => clearTimeout(timer);
  }, []);
  if (found === undefined) return null;
  return found === null ? <Login /> : <Dashboard user={found.user} />;
}
