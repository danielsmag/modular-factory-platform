// Static markup only. The imperative views find these nodes by id and update them, so React must
// never re-render this component: it takes no props and is memoised.
import { memo } from "react";
import type { User } from "../lib/session";

function SidebarView({ user }: { user: User | null }) {
  return (
    <aside className="side" id="side">
      <a className="brand" href="#/overview" aria-label="mfactory, Job desk">
        <svg viewBox="0 0 24 24" fill="none" stroke="#5b9cff" strokeWidth="2" aria-hidden="true"><path d="M3 21V10l6 4V10l6 4V4h6v17z"/></svg>
        <span className="brand-name">mfactory</span>
      </a>
      <nav className="nav" aria-label="Views">
        <div className="nav-group">Work</div>
        <a href="#/overview" data-view="overview" title="Job desk"><svg className="nav-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16M15 4v16"/></svg><span className="nav-label">Job desk</span><span id="need-count" className="nav-count" hidden>0</span></a>
        <a href="#/jobs" data-view="jobs" title="Jobs"><svg className="nav-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><path d="M9 6h11M9 12h11M9 18h11"/><path d="M4 6h.01M4 12h.01M4 18h.01"/></svg><span className="nav-label">Jobs</span></a>
        <a href="#/board" data-view="board" title="Trackers"><svg className="nav-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><path d="M4 5h16v14H4zM4 10h16M10 10v9"/></svg><span className="nav-label">Trackers</span></a>
        <div className="nav-group">Setup</div>
        <a href="#/projects" data-view="projects" title="Projects"><svg className="nav-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/></svg><span className="nav-label">Projects</span></a>
        <a href="#/pipeline" data-view="pipeline" title="Pipelines"><svg className="nav-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><path d="M4 7h6v4H4zM14 13h6v4h-6zM7 11v2h10"/></svg><span className="nav-label">Pipelines</span></a>
        {/* Hovering or focusing Agents opens a small flyout with Agents, Evals and Policies: plain CSS, see .nav-fly. */}
        <div className="nav-fly">
          <a href="#/agents" data-view="agents" data-views="agents evals policies" title="Agents" aria-haspopup="true"><svg className="nav-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><rect x="4" y="8" width="16" height="11" rx="2"/><path d="M12 4v4M9 13h.01M15 13h.01M9 16.5h6"/></svg><span className="nav-label">Agents</span><svg className="nav-caret" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg></a>
          <div className="fly">
            <div className="fly-panel">
              <a className="fly-self" href="#/agents" data-view="agents" tabIndex={-1}>Agents</a>
              <a href="#/evals" data-view="evals">Evals</a>
              <a href="#/policies" data-view="policies">Policies</a>
            </div>
          </div>
        </div>
        <a href="#/planner" data-view="planner" title="Planner"><svg className="nav-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><path d="M12 3l7 4v5c0 4.5-3 7.5-7 9-4-1.5-7-4.5-7-9V7z"/></svg><span className="nav-label">Planner</span><span id="planner-badge" className="planner-badge" hidden /></a>
        {/* Settings has a flyout too, as Airflow's Admin menu. Without sign-in there are no people pages. */}
        <div className="nav-fly">
          <a href="#/config/connections" data-view="config" title="Settings" aria-haspopup="true"><svg className="nav-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><circle cx="12" cy="12" r="3"/><path d="M12 3v2M12 19v2M3 12h2M19 12h2M5.6 5.6l1.4 1.4M17 17l1.4 1.4M18.4 5.6 17 7M7 17l-1.4 1.4"/></svg><span className="nav-label">Settings</span><svg className="nav-caret" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><path d="M9 6l6 6-6 6"/></svg></a>
          <div className="fly">
            <div className="fly-panel">
              <a href="#/config/connections" data-view="config" data-page="connections">Connections</a>
              {user?.org_admin && <a href="#/config/users" data-view="config" data-page="users">Users</a>}
              {user && <a href="#/config/teams" data-view="config" data-page="teams">Teams</a>}
              {user && <a href="#/config/desks" data-view="config" data-page="desks">Job desks</a>}
              <a href="#/config/budgets" data-view="config" data-page="budgets">Budgets</a>
              {(!user || user.org_admin) && <a href="#/config/audit" data-view="config" data-page="audit">Audit log</a>}
            </div>
          </div>
        </div>
      </nav>
      <div className="side-foot">
        <div className="mode">
          <div className="mode-label">Factory mode</div>
          <div className="mode-on" aria-current="true"><svg className="nav-ico" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2" aria-hidden="true"><rect x="3" y="4" width="18" height="12" rx="2"/><path d="M8 20h8M12 16v4"/></svg>Local mode</div>
        </div>
        <div className="side-meta">
          <strong>mfactory</strong>
          <span id="side-ver"></span>
        </div>
      </div>
    </aside>
  );
}

export const Sidebar = memo(SidebarView);
