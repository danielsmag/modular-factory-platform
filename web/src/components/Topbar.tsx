// Static markup only; see Sidebar for why it must not re-render.
import { memo } from "react";

function TopbarView() {
  return (
    <header className="top">
      <button type="button" id="side-toggle" className="side-toggle" aria-controls="side" aria-expanded="true" aria-label="Close sidebar">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><path d="M15 6l-6 6 6 6"/></svg>
      </button>
      <div id="filters" className="filters" role="group" aria-label="Projects"></div>
      <div className="tools">
        <label className="search">
          <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5"/></svg>
          <span className="sr">Filter this view</span>
          <input id="search" type="search" placeholder="Filter" autoComplete="off" spellCheck={false} />
          <kbd id="hotkey">Ctrl K</kbd>
        </label>
        <div className="live" id="live"><span className="live-k">Factory</span><span id="live-readout"><span id="live-status" role="status">connecting</span><span id="clock" aria-hidden="true"></span></span></div>
        <a className="cta" href="https://github.com/danielsmag/modular-factory-platform/tree/master/docs" target="_blank" rel="noopener noreferrer">Docs</a>
      </div>
    </header>
  );
}

export const Topbar = memo(TopbarView);
