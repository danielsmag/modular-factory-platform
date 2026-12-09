import { memo, useEffect } from "react";
import { Sidebar } from "./components/Sidebar";
import { Topbar } from "./components/Topbar";

function ShellView() {
  return (
    <>
      <div className="app">
        <Sidebar />
        {/* The Pipelines view's files sidebar; the legacy renderer fills it and shows it. */}
        <aside className="side2" id="side2" aria-label="Files" hidden />
        <div className="shell">
          <Topbar />
          <main className="page" id="view" aria-live="off" />
          <footer>
            <span id="foot-left" />
            <span id="foot-right" />
          </footer>
        </div>
      </div>
      <div id="layer" />
    </>
  );
}

// The shell is static, so React renders it once and never touches it again.
const Shell = memo(ShellView);

export function App() {
  useEffect(() => {
    // The views are the legacy imperative renderer (src/legacy/dashboard.ts). It looks nodes up by id, so it
    // starts only after the shell is in the document.
    let cancelled = false;
    void import("./legacy/dashboard").then((legacy) => {
      if (!cancelled) legacy.start();
    });
    return () => {
      cancelled = true;
    };
  }, []);
  return <Shell />;
}
