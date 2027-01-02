// Static markup only; see Sidebar for why it must not re-render.
import { memo } from "react";
import { signOut, type User } from "../lib/session";

function TopbarView({ user }: { user: User | null }) {
  return (
    <header className="top">
      <button type="button" id="side-toggle" className="side-toggle" aria-controls="side" aria-expanded="true" aria-label="Close sidebar">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><path d="M15 6l-6 6 6 6"/></svg>
      </button>
      <div className="tools">
        <div className="live" id="live"><span className="live-k">Factory</span><span id="live-readout"><span id="live-status" role="status">connecting</span><span id="clock" aria-hidden="true"></span></span></div>
        <button type="button" id="planner-toggle" className="cta" aria-controls="planner-panel" aria-expanded="false">Planner</button>
        <a className="cta" href="https://danielsmag.github.io/modular-factory-platform/" target="_blank" rel="noopener noreferrer">Docs</a>
        {user && (
          <div className="user-menu">
            <button type="button" className="cta" aria-haspopup="true">{user.name}</button>
            <div className="fly">
              <div className="fly-panel">
                <span className="user-who muted">{user.username}{user.org_admin ? ", organization admin" : ""}</span>
                <a href="#/user/profile">Profile</a>
                <a href="#/user/password">Password</a>
                <a href="#/user/tokens">API tokens</a>
                <button type="button" onClick={() => void signOut()}>Sign out</button>
              </div>
            </div>
          </div>
        )}
      </div>
    </header>
  );
}

export const Topbar = memo(TopbarView);
