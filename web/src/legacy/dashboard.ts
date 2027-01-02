// @ts-nocheck
// The page's imperative renderer: the router, the Trackers board and what the views share. It is being
// replaced view by view with React components; until then App mounts it with start().
import { el, svg } from "../lib/dom";
import { dagLegend, dagView } from "../lib/dag";
import { elapsed as elapsedClock, versionLabel } from "../lib/format";
import { appVersion } from "../lib/api";
import { refresh as refreshAgentData } from "../views/agent-data";
import { agentRoute, agentsView } from "../views/agents";
import { connectionsView, isEditingConnection } from "../views/connections";
import type { User } from "../lib/session";
import { accountView, resetAccount } from "../views/account";
import { resetTeams, teamsView } from "../views/teams";
import { auditView, resetAudit } from "../views/audit";
import { budgetsView, resetBudgets } from "../views/budgets";
import { desksView, resetDesks } from "../views/desks";
import { resetUsers, usersView } from "../views/users";
import { policiesView } from "../views/policies";
import { plannerView, startFindings } from "../views/planner";
import { evalRoute, evalsView } from "../views/evals";
import { refresh as refreshJobData } from "../views/job-data";
import { bindFilePanes, bindShellResize } from "../lib/pane-resize";
import { jobDesk } from "../views/job-desk";
import { isEditingJob, jobFilesSidebar, jobsRoute, jobsView as jobListView } from "../views/jobs";
import { filesSidebar, pipelineRoute, pipelinesView } from "../views/pipelines";
import { searchIcon } from "../lib/table-box";
import { homeBanner, projectsView } from "../views/projects";
// Everything shown here may come from a GitHub issue, so no markup is ever built
// from strings: nodes are created one by one and text goes in as text.
const REFRESH_MS = 5000;
const QUEUE_MS = 15000;
// The Board's Jira and GitHub blocks: how old an answer may get, and how often to look for old ones.
const FEED_MS = 60000;
const FEED_TICK_MS = 15000;
const BLOCKS_KEY = "mfactory.board.collapsed";
const GH_FILTER_KEY = "mfactory.github.filter";
const GH_FILTER_NAMES = ["all", "mine", "outside"];
// View settings kept in this browser, as JSON. Storage can be missing or refuse, so every read has a fallback.
const prefs = {
  get(key, fallback) {
    try {
      if (typeof localStorage === "undefined") return fallback;
      const raw = localStorage.getItem(key);
      return raw === null ? fallback : JSON.parse(raw);
    } catch (error) {
      return fallback;
    }
  },
  set(key, value) {
    try {
      if (typeof localStorage !== "undefined") localStorage.setItem(key, JSON.stringify(value));
    } catch (error) {}
  },
};
function storedFolds() {
  const found = prefs.get(BLOCKS_KEY, []);
  return Array.isArray(found) ? found.filter((id) => typeof id === "string") : [];
}
function storedFilter() {
  const found = prefs.get(GH_FILTER_KEY, "all");
  return GH_FILTER_NAMES.indexOf(found) >= 0 ? found : "all";
}
const state = {
  index: null, graph: null, config: null, error: null, query: "", openIssue: null,
  workspace: false, projects: [], homeProblems: [], queueRows: [], queueErrors: [], queueStale: false,
  planUsage: null,
  feeds: { jira: {}, github: {} }, jiraPicker: null,
  ghFilter: storedFilter(), collapsed: new Set(storedFolds()),
  memo: new Map(), projectsStamp: 0, queueStamp: 0,
  pipelines: null, jobFilter: prefs.get("mfactory.jobs.filter", "all"), pipeView: prefs.get("mfactory.pipeView", "default"),
  appVersion: "",
};

// An issue as people write it: a GitHub number gets "#", a named key such as PROJ-123 is shown as it is.
function issueRef(key) {
  const text = key == null ? "" : String(key);
  return /^\d+$/.test(text) ? "#" + text : text;
}
// A link the page may follow: a web address, or a server on this machine such as a local Jira.
const WEB_URL = /^(?:https:\/\/\S+|http:\/\/(?:127\.0\.0\.1|localhost)(?::\d+)?(?:\/\S*)?)$/;
function link(url, text) {
  // Only those become links; anything else is shown as plain text.
  return WEB_URL.test(url || "") ? el("a", { class: "ext", href: url, target: "_blank", rel: "noopener noreferrer", text }) : el("span", { class: "mono", text });
}
function icon(path) {
  const node = svg("svg", { viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", "stroke-width": 2, "aria-hidden": "true" });
  node.append(svg("path", { d: path }));
  return node;
}

// ---- data helpers ----
const time = (stamp) => (stamp ? new Date(stamp).getTime() : null);
function ago(stamp) {
  const t = time(stamp);
  if (!t) return "-";
  const s = Math.max(0, (Date.now() - t) / 1000);
  if (s < 90) return "just now";
  if (s < 5400) return Math.round(s / 60) + "m ago";
  if (s < 129600) return Math.round(s / 3600) + "h ago";
  return Math.round(s / 86400) + "d ago";
}
function span(seconds) {
  if (seconds === null || seconds === undefined || isNaN(seconds)) return "-";
  if (seconds < 60) return Math.round(seconds) + "s";
  if (seconds < 3600) return Math.round(seconds / 60) + "m";
  if (seconds < 172800) return (seconds / 3600).toFixed(1).replace(/\.0$/, "") + "h";
  return Math.round(seconds / 86400) + "d";
}
function visibleProjects() {
  return state.workspace ? state.projects : [];
}
// Whether the page shows the Trackers board.
function onBoard() {
  return route().view === "board";
}
function showsProjects() {
  return state.workspace && visibleProjects().length > 1;
}
function projectLabel(project) {
  const name = project.name || project.id;
  const shared = state.projects.filter((item) => (item.name || item.id) === name).length > 1;
  return shared ? project.id : name;
}

// ---- board ----
function ageText(kind, stamp) {
  if (kind === "span") {
    const start = time(stamp);
    if (!start) return "-";
    return span((Date.now() - start) / 1000);
  }
  if (kind === "clock") {
    // A run that goes on, to the second: "1m 12s".
    const begun = time(stamp);
    return begun ? elapsedClock((Date.now() - begun) / 1000) : "-";
  }
  if (kind === "since") {
    const label = ago(stamp);
    return label === "-" ? "since -" : "since " + label;
  }
  return ago(stamp);
}
function ageNode(stamp, kind) {
  const text = ageText(kind, stamp);
  if (!time(stamp)) return el("span", { text });
  return el("span", { "data-age": stamp, "data-age-kind": kind, text });
}
function paintAges() {
  document.querySelectorAll("[data-age]").forEach((node) => {
    const text = ageText(node.getAttribute("data-age-kind") || "ago", node.getAttribute("data-age"));
    if (node.textContent !== text) node.textContent = text;
  });
}
function closeIssue() {
  state.openIssue = null;
  render();
}
function plural(count, word) {
  return count + " " + word + (count === 1 ? "" : "s");
}
function day(stamp) {
  const found = /^\d{4}-\d{2}-\d{2}/.exec(String(stamp || ""));
  return found ? found[0] : "";
}
function labelChips(labels) {
  return (Array.isArray(labels) ? labels : []).map((name) => el("span", { class: "chip", text: name }));
}
function issueDrawerState(row) {
  return { project: row.project, issue: String(row.issue), row, data: null, error: null, focus: true };
}
function sameIssue(row) {
  return !!(state.openIssue && state.openIssue.project === row.project && state.openIssue.issue === String(row.issue));
}
function issueUrl(drawer) {
  return "/projects/" + encodeURIComponent(drawer.project) + "/issues/" + encodeURIComponent(drawer.issue);
}
function openIssue(row) {
  if (sameIssue(row)) return;
  state.openIssue = issueDrawerState(row);
  render();
  fetchIssue(state.openIssue);
}
async function fetchIssue(drawer) {
  const fallback = "Could not load issue " + issueRef(drawer.issue) + ".";
  let data = null;
  let error = null;
  try {
    const res = await fetch(issueUrl(drawer), { cache: "no-store" });
    const body = await res.json().catch(() => null);
    if (res.ok && body) data = body;
    else error = (body && body.error) || fallback;
  } catch (failure) {
    error = fallback;
  }
  if (state.openIssue !== drawer) return;
  drawer.data = data;
  drawer.error = error;
  render();
}
// The issue's text and its comments, as an array of nodes.
function issueBody(open) {
  if (open.error) return [el("p", { class: "error", text: open.error })];
  const issue = open.data;
  if (!issue) return [el("p", { class: "kempty", text: "Loading..." })];
  const comments = Array.isArray(issue.comments) ? issue.comments : [];
  const byline = (comment) => [comment.author && person(comment.author, null, open.project, open.issue), day(comment.created_at)]
    .filter(Boolean).join(", ");
  return [
    issue.body ? el("pre", { class: "issue-said", text: issue.body }) : el("p", { class: "kempty", text: "No description." }),
    el("h3", { text: plural(Number(issue.comment_count) || comments.length, "comment") }),
    ...comments.map((comment) => el("article", {},
      el("p", { class: "dim", text: byline(comment) }), el("pre", { class: "issue-said", text: comment.body || "" }))),
  ];
}
// The issue picked on the board, in a panel over the page's right side.
function issuePanel() {
  const open = state.openIssue;
  const row = state.queueRows.find((item) => item.project === open.project && String(item.issue) === open.issue) || open.row;
  const found = open.data || {};
  const pick = (name) => found[name] || row[name];
  const project = state.projects.find((item) => item.id === open.project);
  const name = "issue " + issueRef(open.issue);
  const source = link(found.url || row.issue_url, "Open " + name);
  source.setAttribute("data-focus", "issue-link");
  const author = pick("author");
  const fact = (label, ...value) => [el("dt", { text: label }), el("dd", {}, value)];
  const dated = (label, stamp) => (day(stamp) ? fact(label, day(stamp) + ", ", ageNode(stamp, "ago")) : []);
  const labels = open.data ? open.data.labels : row.labels;
  return el("div", { class: "veil", onclick: (event) => { if (event.target === event.currentTarget) closeIssue(); } },
    el("section", { class: "issue-panel", role: "dialog", "aria-modal": "true", "aria-labelledby": "issue-title" },
      el("header", { class: "issue-bar" },
        el("span", { class: "dim", text: project ? projectLabel(project) : open.project }),
        source,
        el("button", { type: "button", class: "issue-close", "data-close": "true", "data-focus": "issue-close", text: "Close", onclick: closeIssue })),
      el("div", { class: "issue-text", tabindex: 0, "data-focus": "issue-text" },
        el("h2", { id: "issue-title", text: pick("title") || row.note || name }),
        el("dl", { class: "issue-facts" },
          row.action ? fact("Queue", row.action) : [],
          author ? fact("Author", person(author, null, open.project, open.issue)) : [],
          (labels || []).length ? fact("Labels", labelChips(labels)) : [],
          dated("Opened", pick("created_at")),
          dated("Updated", pick("updated_at"))),
        issueBody(open))));
}
function boardSub() {
  if (!state.workspace) return "";
  const projects = visibleProjects();
  if (projects.length === 1) return projects[0].description || projects[0].path || "";
  return projects.length + " projects";
}
function problemLines() {
  if (!state.workspace) return [];
  const lines = [];
  const notices = [];
  visibleProjects().forEach((project) => {
    const who = showsProjects() ? (project.name || project.id) + ": " : "";
    if (project.error) lines.push(who + String(project.error));
    if (project.notice) notices.push(who + String(project.notice));
  });
  state.queueErrors.forEach((item) => {
    const text = String(item);
    if (visibleProjects().some((project) => text.indexOf(project.id + ": ") === 0)) lines.push(text);
  });
  return lines.map((text) => el("p", { class: "error", text }))
    .concat(notices.map((text) => el("p", { class: "stale", text })));
}
function boardNarrow() {
  return typeof matchMedia !== "undefined" && matchMedia("(max-width: 700px)").matches;
}
// A board's lanes side by side. A phone shows one at a time, with a menu to choose it.
function columnStrip(key, cols, renderOne) {
  if (!cols.length) return null;
  const lanes = (shown) => el("div", { class: "lanes", "data-scroll-key": key }, shown.map((col) => renderOne(col, cols.indexOf(col))));
  if (!boardNarrow() || cols.length === 1) return lanes(cols);
  if (!state.colIndex) state.colIndex = {};
  const at = Math.min(state.colIndex[key] || 0, cols.length - 1);
  return el("div", {},
    el("select", {
      class: "lane-pick", "aria-label": "Column", "data-focus": "lane:" + key,
      onchange: (event) => { state.colIndex[key] = Number(event.target.value); render(); },
    }, cols.map((col, index) => el("option", { value: String(index), selected: index === at, text: col.name }))),
    lanes([cols[at]]));
}
function board() {
  const head = el("div", { class: "head" },
    el("div", {}, el("h1", { text: "Trackers" }), el("p", { class: "sub", text: boardSub() })));
  const projects = visibleProjects();
  // Files served without the dashboard's server have no Jira or GitHub routes.
  if (!projects.length) return [head, ...problemLines(), el("p", { class: "kempty", text: "No projects yet." })];
  const nodes = [head, boardSearch(), ...problemLines(), jiraBlock(projects), githubBlock(projects)];
  if (state.openIssue) nodes.push(issuePanel());
  return nodes;
}
// The search box over the board.
function boardSearch() {
  return el("div", { class: "trackers-bar" },
    el("label", { class: "tbox-search" }, searchIcon(),
      el("input", {
        type: "search", class: "tbox-input", placeholder: "Search issues", value: state.query, "aria-label": "Search trackers",
        "data-focus": "trackers-search",
        oninput: (event) => {
          state.query = event.target.value;
          render();
        },
      })));
}

// ---- the board's blocks: Jira boards and GitHub issues ----
// Each block folds, and the browser remembers which. A block's nodes are reused while what they show is
// unchanged, so the 5 s refresh of the page does not rebuild hundreds of cards.
function blockOpen(id) {
  return !state.collapsed.has(id);
}
function toggleBlock(id) {
  if (state.collapsed.has(id)) state.collapsed.delete(id);
  else state.collapsed.add(id);
  prefs.set(BLOCKS_KEY, Array.from(state.collapsed));
  render();
  if (blockOpen(id)) refreshFeeds(false);
}
function safeId(id) {
  return String(id).replace(/[^A-Za-z0-9_-]/g, "-");
}
function foldButton(id, title, extra) {
  const open = blockOpen(id);
  return el("button", {
    type: "button", class: "fold", "aria-expanded": open ? "true" : "false", "aria-controls": "body-" + safeId(id),
    "data-focus": "fold:" + id, onclick: () => toggleBlock(id),
  }, icon("m9 6 6 6-6 6"), el("span", { class: "fold-title", text: title }), extra || null);
}
function blockSection(id, title, count, tools, build) {
  const open = blockOpen(id);
  const counted = count === null || count === undefined ? null : el("span", { class: "count", text: String(count) });
  return el("section", { class: "block" + (open ? "" : " folded"), "aria-label": title },
    el("div", { class: "block-head" },
      el("h2", {}, foldButton(id, title, counted)),
      el("div", { class: "block-tools" }, tools)),
    el("div", { class: "block-body", id: "body-" + safeId(id), hidden: !open }, open ? build() : null));
}
function memo(id, key, build) {
  const hit = state.memo.get(id);
  if (hit && hit.key === key) return hit.node;
  const node = build();
  state.memo.set(id, { key, node });
  return node;
}
function openIssueKey() {
  return state.openIssue ? state.openIssue.project + ":" + state.openIssue.issue : "";
}
function refreshButton(name, block) {
  return el("button", {
    type: "button", class: "refresh", title: "Read again", "aria-label": "Read " + name + " again",
    "data-focus": "refresh:" + block, onclick: () => refreshFeeds(true, block),
  }, icon("M20 11a8 8 0 1 0-2.3 5.7M20 4v7h-7"));
}
function updatedNode(entries) {
  const times = entries.filter((entry) => entry && entry.at).map((entry) => entry.at);
  if (!times.length) return null;
  return el("span", { class: "src" }, "updated ", ageNode(new Date(Math.min(...times)).toISOString(), "ago"));
}
// Jira writes "+0000"; a browser reads "+00:00" for certain.
function isoStamp(stamp) {
  return typeof stamp === "string" ? stamp.replace(/([+-]\d{2})(\d{2})$/, "$1:$2") : stamp;
}
function queuedIssue(projectId, key) {
  return state.queueRows.some((row) => row.project === projectId && String(row.issue) === String(key)
    && (row.action === "new" || row.action === "hold"));
}
function queueLabelOf(project) {
  return (project.labels && project.labels.queue) || "factory";
}
function textMatches(values) {
  const q = state.query.trim().toLowerCase();
  return !q || values.some((value) => String(value || "").toLowerCase().includes(q));
}

// ---- reading the blocks' data ----
function feedUrl(project, tail, fresh) {
  return "/projects/" + encodeURIComponent(project) + tail + (fresh ? "?fresh=1" : "");
}
async function getFeed(url) {
  try {
    const res = await fetch(url, { cache: "no-store" });
    const body = await res.json().catch(() => null);
    if (res.ok && body) return { data: body, error: null };
    return { data: null, error: (body && body.error) || "Could not load it (" + res.status + ")." };
  } catch (error) {
    return { data: null, error: "Could not reach the dashboard's server." };
  }
}
// Keep an answer; true when it differs from the one before, so the page draws again only then.
function keepFeed(holder, key, found) {
  const json = JSON.stringify([found.data, found.error]);
  const before = holder[key];
  holder[key] = { at: Date.now(), data: found.data, error: found.error, json };
  return !before || before.json !== json;
}
const JIRA_FILTER_PREFIX = "mfactory.jira.filter.";
function sameName(left, right) {
  return String(left || "").toLowerCase() === String(right || "").toLowerCase();
}
function jiraConfigured(data) {
  const raw = data && Array.isArray(data.assignees) ? data.assignees : [];
  return raw.filter((name) => typeof name === "string" && name);
}
function jiraMineOnly(data) {
  const people = jiraConfigured(data);
  if (!people.length) return true;
  return people.length === 1 && !!(data && data.me && sameName(people[0], data.me));
}
function jiraChoice(id, data) {
  const saved = prefs.get(JIRA_FILTER_PREFIX + id, null);
  if (saved === "all" || saved === "list") return saved;
  return jiraMineOnly(data) ? "all" : "list";
}
function jiraMatchNames(data) {
  const people = jiraConfigured(data);
  if (people.length) return people;
  return data && data.me ? [data.me] : [];
}
function jiraListLabel(data) {
  return jiraMineOnly(data) ? "Assigned to me" : jiraConfigured(data).join(", ");
}
function setJiraChoice(id, name) {
  prefs.set(JIRA_FILTER_PREFIX + id, name);
  render();
}
function jiraFilterTabs(project, data) {
  const current = jiraChoice(project.id, data);
  const tabs = [["all", "All"], ["list", jiraListLabel(data)]];
  return el("div", { class: "tabs", role: "group", "aria-label": "Which cards" }, tabs.map(([name, label]) => el("button", {
    type: "button", "aria-pressed": current === name ? "true" : "false", title: label,
    "data-focus": "jif:" + project.id + ":" + name, text: label,
    onclick: () => setJiraChoice(project.id, name),
  })));
}
function jiraHolder(id) {
  if (!state.feeds.jira[id]) state.feeds.jira[id] = { boards: null, board: {} };
  return state.feeds.jira[id];
}
function boardFold(projectId, board) {
  return "jira:" + projectId + ":" + board;
}
// The boards picked for a project in this browser, or the project's own board until one is picked.
function pickedBoards(id) {
  const saved = prefs.get("mfactory.jira.boards." + id, null);
  if (Array.isArray(saved)) return saved.filter((n) => Number.isInteger(n) && n > 0);
  const entry = state.feeds.jira[id] && state.feeds.jira[id].boards;
  const configured = entry && entry.data ? entry.data.configured : null;
  return Number.isInteger(configured) && configured > 0 ? [configured] : [];
}
// Feeds being read now, by address: a feed is never asked for twice at once.
const feedsInFlight = new Set();
let drawQueued = false;
// Draw once for every feed that landed since the last frame, so a fast feed never waits for a slow one.
function drawSoon() {
  if (drawQueued) return;
  drawQueued = true;
  const draw = () => {
    drawQueued = false;
    if (onBoard()) render();
  };
  if (typeof requestAnimationFrame === "function") requestAnimationFrame(draw);
  else setTimeout(draw, 0);
}
async function loadFeed(holder, key, url) {
  const id = url.split("?")[0];
  if (feedsInFlight.has(id)) return;
  feedsInFlight.add(id);
  try {
    if (keepFeed(holder, key, await getFeed(url))) drawSoon();
  } finally {
    feedsInFlight.delete(id);
  }
}
// Read the feeds that are open and old, or all of them with `force`. `only` limits it to one block.
function refreshFeeds(force, only) {
  if (!state.workspace || !onBoard()) return;
  const now = Date.now();
  const due = (entry) => force || !entry || now - entry.at >= FEED_MS;
  visibleProjects().forEach((project) => {
    const id = project.id;
    if ((!only || only === "jira") && blockOpen("jira")) {
      const holder = jiraHolder(id);
      const boards = () => {
        const data = holder.boards && holder.boards.data;
        if (!data || data.off || data.note) return;
        pickedBoards(id).forEach((board) => {
          if (blockOpen(boardFold(id, board)) && due(holder.board[board])) {
            loadFeed(holder.board, board, feedUrl(id, "/jira/boards/" + board, force));
          }
        });
      };
      if (due(holder.boards)) loadFeed(holder, "boards", feedUrl(id, "/jira/boards", force)).then(boards);
      else boards();
    }
    if ((!only || only === "github") && blockOpen("github") && due(state.feeds.github[id])) {
      loadFeed(state.feeds.github, id, feedUrl(id, "/github/issues", force));
    }
  });
}

// ---- the Jira block ----
function jiraBlock(projects) {
  const many = projects.length > 1;
  const shown = projects.filter((project) => {
    const entry = state.feeds.jira[project.id] && state.feeds.jira[project.id].boards;
    return !(many && entry && entry.data && entry.data.off);
  });
  const entries = [];
  let boards = 0;
  shown.forEach((project) => {
    const holder = state.feeds.jira[project.id];
    if (!holder) return;
    entries.push(holder.boards);
    const data = holder.boards && holder.boards.data;
    if (data && !data.off && !data.note) {
      const picked = pickedBoards(project.id);
      boards += picked.length;
      picked.forEach((board) => entries.push(holder.board[board]));
    }
  });
  const tools = [updatedNode(entries), refreshButton("Jira", "jira")];
  return blockSection("jira", "Jira", boards || null, tools, () => (shown.length
    ? shown.map((project) => jiraArea(project, many))
    : el("p", { class: "kempty", text: "No project here takes jobs from Jira." })));
}
function jiraArea(project, many) {
  const id = project.id;
  const entry = state.feeds.jira[id] && state.feeds.jira[id].boards;
  const area = (...kids) => el("div", { class: "jira-area" }, many ? el("h3", { class: "block-title", text: projectLabel(project) }) : null, kids);
  if (!entry) return area(el("p", { class: "kempty", text: "Loading..." }));
  if (entry.error) return area(el("p", { class: "error", text: entry.error }));
  const data = entry.data;
  if (data.off || data.note) return area(el("p", { class: "notice", text: data.off || data.note }));
  const picked = pickedBoards(id);
  const names = picked.map((board) => {
    const found = (data.boards || []).find((item) => item.id === board);
    return found ? found.name : "board " + board;
  });
  return area(
    el("div", { class: "jira-tools" },
      el("button", {
        type: "button", class: "picker-open", "aria-haspopup": "dialog", "data-focus": "picker:" + id,
        onclick: () => openPicker(id),
      }, "Boards: ", el("span", { text: names.length ? names.join(", ") : "none chosen" }), " ▾"),
      jiraFilterTabs(project, data)),
    picked.length ? picked.map((board) => jiraBoard(project, data, board))
      : el("p", { class: "kempty", text: "No board chosen. Choose one or several to see them here." }));
}
function jiraBoard(project, boards, board) {
  const fold = boardFold(project.id, board);
  const info = (boards.boards || []).find((item) => item.id === board) || null;
  const entry = jiraHolder(project.id).board[board];
  const view = entry && entry.data;
  const title = (view && view.board && view.board.name) || (info && info.name) || "Board " + board;
  const facts = [info && info.project, (view && view.board && view.board.type) || (info && info.type)].filter(Boolean).join(" · ");
  const url = (view && view.board && view.board.url) || (info && info.url);
  const open = blockOpen(fold);
  return el("section", { class: "jboard", "aria-label": title },
    el("div", { class: "jboard-head" },
      el("h3", {}, foldButton(fold, title, facts ? el("span", { class: "dim", text: facts }) : null)),
      url ? link(url, "open in Jira") : null,
      view && view.truncated ? el("span", { class: "src", text: "showing " + view.shown + " of " + view.total }) : null),
    el("div", { id: "body-" + safeId(fold), hidden: !open }, open ? boardBody(project, board, entry, boards) : null));
}
function dropBoard(project, board) {
  prefs.set("mfactory.jira.boards." + project, pickedBoards(project).filter((n) => n !== board));
  render();
}
function boardBody(project, board, entry, boards) {
  if (!entry) return el("p", { class: "kempty", text: "Loading..." });
  if (entry.error) {
    return el("div", { class: "board-error" },
      el("p", { class: "error", text: entry.error }),
      el("button", { type: "button", class: "drop-board", "data-focus": "drop:" + project.id + ":" + board,
        text: "Remove this board", onclick: () => dropBoard(project.id, board) }));
  }
  const scroll = "jira:" + project.id + ":" + board;
  const columns = entry.data.columns || [];
  const narrow = boardNarrow() ? "n" : "w";
  const picked = state.colIndex && state.colIndex[scroll];
  const mode = jiraChoice(project.id, boards);
  const names = jiraMatchNames(boards);
  return memo(scroll, [entry.json, state.query, state.projectsStamp, state.queueStamp, openIssueKey(), narrow, picked, mode, names.join("\n")].join("\n"), () =>
    columnStrip(scroll, columns, (col, index) => {
      const cards = (col.cards || []).filter((card) => textMatches([card.key, card.title, card.status, card.assignee, card.type, ...(card.labels || [])])
        && (mode !== "list" || names.some((name) => sameName(card.assignee, name))));
      return el("section", { class: "lane", "aria-label": col.name },
        el("h4", { class: "lane-name", text: col.name + " (" + cards.length + ")" }),
        el("div", { class: "lane-tickets", "data-scroll-key": scroll + ":" + index },
          cards.length ? cards.map((card) => jiraCard(project, card)) : el("p", { class: "kempty", text: "No cards." })));
    }));
}
function priorityClass(priority) {
  return /highest|high|blocker|critical/i.test(String(priority || "")) ? "hot" : "";
}
function jiraCard(project, card) {
  const changed = isoStamp(card.updated_at);
  const row = { project: project.id, issue: card.key, title: card.title, issue_url: card.url, labels: card.labels,
    author: null, created_at: null, updated_at: changed, action: "" };
  const facts = [
    card.type && el("span", { text: card.type }),
    card.priority && el("span", { class: priorityClass(card.priority), text: card.priority }),
    card.assignee && el("span", { text: card.assignee }),
  ].filter(Boolean);
  return el("button", {
    type: "button", class: "ticket", "aria-pressed": String(sameIssue(row)), "data-focus": "jcard:" + project.id + ":" + card.key,
    onclick: () => openIssue(row),
  },
    el("span", { class: "ticket-title", text: card.title }),
    facts.length ? el("span", { class: "ticket-facts" }, facts) : null,
    (card.labels || []).length ? el("span", { class: "ticket-facts" }, labelChips(card.labels)) : null,
    el("span", { class: "ticket-key" }, el("span", { class: "mono", text: card.key }), changed ? ageNode(changed, "ago") : null));
}

// ---- the board picker: a dialog outside #view, so a refresh of the page never rebuilds it ----
function openPicker(project) {
  state.jiraPicker = { project, query: "" };
  renderPicker();
}
function closePicker() {
  const picker = state.jiraPicker;
  if (!picker) return;
  state.jiraPicker = null;
  renderPicker();
  restoreFocus(document.getElementById("view"), "picker:" + picker.project);
  refreshFeeds(false);
}
function renderPicker() {
  const layer = document.getElementById("layer");
  if (!layer) return;
  const picker = state.jiraPicker;
  if (!picker) {
    layer.replaceChildren();
    return;
  }
  const project = state.projects.find((item) => item.id === picker.project);
  const entry = state.feeds.jira[picker.project] && state.feeds.jira[picker.project].boards;
  const boards = entry && entry.data && Array.isArray(entry.data.boards) ? entry.data.boards : [];
  const list = el("div", { class: "picker-list", role: "group", "aria-label": "Boards" });
  const foot = el("span", { class: "src" });
  const input = el("input", {
    type: "search", class: "picker-search", placeholder: "Filter boards...", "aria-label": "Filter boards",
    autocomplete: "off", spellcheck: "false",
    oninput: (event) => { picker.query = event.target.value; fillPicker(list, foot, boards); },
  });
  const dialog = el("div", { class: "picker", role: "dialog", "aria-modal": "true", "aria-labelledby": "picker-title", onkeydown: keepFocusIn },
    el("div", { class: "picker-head" },
      el("h3", { id: "picker-title", text: "Choose Jira boards" }),
      project ? el("span", { class: "src", text: projectLabel(project) }) : null),
    input, list,
    el("div", { class: "picker-foot" }, foot, el("button", { type: "button", class: "pick-done", text: "Done", onclick: closePicker })));
  layer.replaceChildren(el("div", {
    class: "veil picker-layer", onpointerdown: (event) => { if (event.target === event.currentTarget) closePicker(); },
  }, dialog));
  fillPicker(list, foot, boards);
  input.focus();
}
function fillPicker(list, foot, boards) {
  const picker = state.jiraPicker;
  const chosen = new Set(pickedBoards(picker.project));
  const q = picker.query.trim().toLowerCase();
  const shown = boards.filter((board) => !q || [board.name, board.project, board.type, String(board.id)].some((value) => String(value || "").toLowerCase().includes(q)));
  const groups = new Map();
  shown.forEach((board) => {
    const key = board.project || "Other";
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(board);
  });
  // Boards picked here that Jira no longer shows (deleted, or out of reach): listed ticked, so they can go.
  const known = new Set(boards.map((board) => board.id));
  const lost = Array.from(chosen).filter((id) => !known.has(id) && (!q || ("#" + id).includes(q)))
    .map((id) => ({ id, name: "Board " + id, project: "", type: "not found" }));
  if (lost.length) groups.set("No longer available", lost);
  const nodes = Array.from(groups.entries()).map(([key, items]) => el("div", { class: "picker-group" },
    el("h4", { text: key }),
    items.map((board) => el("label", { class: "picker-item" },
      el("input", { type: "checkbox", checked: chosen.has(board.id), onchange: (event) => pickBoard(picker.project, board.id, event.target.checked, foot) }),
      el("span", { class: "picker-name", text: board.name }),
      el("span", { class: "dim", text: [board.type, "#" + board.id].filter(Boolean).join(" · ") })))));
  list.replaceChildren(...(nodes.length ? nodes : [el("p", { class: "kempty", text: boards.length ? "No board matches." : "No boards to choose from." })]));
  foot.textContent = chosen.size + " chosen";
}
function pickBoard(project, board, on, foot) {
  const picked = pickedBoards(project).filter((n) => n !== board);
  if (on) picked.push(board);
  prefs.set("mfactory.jira.boards." + project, picked);
  foot.textContent = picked.length + " chosen";
  render();
  refreshFeeds(false);
}
function keepFocusIn(event) {
  if (event.key !== "Tab") return;
  const items = Array.from(event.currentTarget.querySelectorAll("input, button"));
  if (!items.length) return;
  const first = items[0], last = items[items.length - 1];
  if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
  else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
}

// ---- the GitHub issues block ----
const GH_FILTERS = [["all", "All"], ["mine", "Assigned to me"], ["outside", "Not in the factory"]];
function setGhFilter(name) {
  state.ghFilter = name;
  prefs.set(GH_FILTER_KEY, name);
  render();
}
function filteredIssues(project, data) {
  return (data.issues || []).filter((issue) => {
    if (!textMatches(["#" + issue.number, issue.title, issue.author, ...(issue.assignees || []), ...(issue.labels || [])])) return false;
    if (state.ghFilter === "mine") return (issue.assignees || []).indexOf(data.me) >= 0;
    if (state.ghFilter === "outside") {
      return !queuedIssue(project.id, issue.number)
        && (issue.labels || []).indexOf(queueLabelOf(project)) < 0;
    }
    return true;
  });
}
function githubBlock(projects) {
  const many = projects.length > 1;
  const parts = projects.map((project) => {
    const entry = state.feeds.github[project.id];
    return { project, entry, list: entry && entry.data ? filteredIssues(project, entry.data) : [] };
  });
  const count = parts.reduce((sum, part) => sum + part.list.length, 0);
  const tools = [
    el("div", { class: "tabs", role: "group", "aria-label": "Which issues" }, GH_FILTERS.map(([name, label]) => el("button", {
      type: "button", "aria-pressed": state.ghFilter === name ? "true" : "false", "data-focus": "ghf:" + name,
      text: label, onclick: () => setGhFilter(name),
    }))),
    updatedNode(parts.map((part) => part.entry)), refreshButton("GitHub issues", "github")];
  return blockSection("github", "GitHub issues", count, tools, () => parts.map((part) => githubArea(part, many)));
}
function githubArea(part, many) {
  const { project, entry, list } = part;
  const area = (...kids) => el("div", { class: "gh-area" }, many ? el("h3", { class: "block-title", text: projectLabel(project) }) : null, kids);
  if (!entry) return area(el("p", { class: "kempty", text: "Loading..." }));
  if (entry.error) return area(el("p", { class: "error", text: entry.error }));
  const data = entry.data;
  const rows = memo("gh:" + project.id, [entry.json, state.query, state.ghFilter, state.projectsStamp, state.queueStamp, openIssueKey()].join("\n"), () => (list.length
    ? el("div", { class: "irows" }, list.map((issue) => issueRow(project, issue)))
    : el("p", { class: "kempty", text: state.query || state.ghFilter !== "all" ? "No issue matches." : "No open issues." })));
  const more = data.truncated
    ? el("p", { class: "src more" }, "The " + (data.issues || []).length + " most recently updated. ", link(data.repo_url ? data.repo_url + "/issues" : null, "All issues on GitHub"))
    : null;
  return area(rows, more);
}
function issueRow(project, issue) {
  const label = queueLabelOf(project);
  const queued = queuedIssue(project.id, issue.number) || (issue.labels || []).indexOf(label) >= 0;
  const row = { project: project.id, issue: String(issue.number), title: issue.title, issue_url: issue.url,
    labels: issue.labels, author: issue.author, created_at: issue.created_at, updated_at: issue.updated_at, action: "" };
  const open = () => openIssue(row);
  return el("article", {
    class: "irow" + (sameIssue(row) ? " on" : ""), tabindex: 0, role: "button", "aria-label": "#" + issue.number + " " + issue.title,
    "data-focus": "irow:" + project.id + ":" + issue.number,
    onclick: (event) => { if (event.target.closest("a")) return; open(); },
    onkeydown: (event) => {
      if (event.target.closest("a")) return;
      if (event.key === "Enter" || event.key === " ") { event.preventDefault(); open(); }
    },
  },
    el("span", { class: "num", text: "#" + issue.number }),
    el("span", { class: "ititle", text: issue.title }),
    el("span", { class: "ichips" },
      queued ? el("span", { class: "chip run", text: "queued" }) : null,
      labelChips((issue.labels || []).filter((name) => !(queued && name === label)))),
    el("span", { class: "imeta" },
      (issue.assignees || []).length ? el("span", { text: issue.assignees.map((login) => "@" + login).join(", ") }) : null,
      issue.author ? el("span", { class: "dim", text: "by @" + issue.author }) : null,
      issue.updated_at ? ageNode(issue.updated_at, "ago") : null));
}

function overview() {
  return jobDesk({ rerender: render, problems: problemLines(), user: currentUser });
}
// ---- pipelines: one or more per project, each a YAML file ----
function pipelinesOf(project) {
  const found = project && project.pipelines && Array.isArray(project.pipelines.pipelines) ? project.pipelines.pipelines : [];
  if (found.length) return found;
  return project && project.graph ? [{ name: "default", description: "", file: "", graph: project.graph, yaml: "" }] : [];
}
function staticPipelines() {
  if (state.pipelines && Array.isArray(state.pipelines.pipelines) && state.pipelines.pipelines.length) return state.pipelines.pipelines;
  return state.graph ? [{ name: "default", description: "", file: "", graph: state.graph, yaml: "" }] : [];
}
function pipeTab(holder, name, label, sub) {
  const on = state[holder] === name;
  return el("button", {
    type: "button", role: "tab", class: "ptab", "aria-selected": String(on), "aria-pressed": on ? "true" : "false",
    "data-focus": holder + ":" + name, onclick: () => { state[holder] = name; prefs.set("mfactory." + holder, name); render(); },
  }, el("span", { class: "mono", text: label }), sub ? el("span", { class: "dim", text: sub }) : null);
}
function pickedPipeline(holder, list) {
  if (!list.some((p) => p.name === state[holder])) return list[0] ? list[0].name : null;
  return state[holder];
}
function stepTable(graph, count) {
  const off = (step) => step.enabled === false;
  const rows = graph.steps.map((step) => el("tr", {},
    el("td", { class: "mono", text: step.name }),
    el("td", {}, el("span", { class: "chip" + (off(step) ? " off" : ""), text: step.type + (off(step) ? " · off" : "") }),
      step.who ? el("div", { class: "dim step-who", text: whoText(step.who) }) : null),
    el("td", { class: "mono wrap" }, (step.edges || []).map((e) => el("div", { class: off(step) && e.outcome !== step.skip ? "dim" : "" },
      e.outcome, el("span", { class: "dim", text: " → " }), e.to, e.max !== null && e.max !== undefined ? el("span", { class: "dim", text: `  max ${e.max}` }) : null))),
    el("td", { class: "mono dim", text: count(step.name) || "-" })));
  return el("div", { class: "scroll" }, el("table", {}, el("thead", {}, el("tr", {}, ["Step", "Type", "Outcomes", "Jobs"].map((t) => el("th", { scope: "col", text: t })))), el("tbody", {}, rows)));
}
function pipelineBlock(project, jobList) {
  const list = project ? pipelinesOf(project) : staticPipelines();
  const holder = "pipeView";
  if (!list.length) return [el("div", { class: "notice", text: "No pipe for this project yet." })];
  const name = pickedPipeline(holder, list);
  const chosen = list.find((p) => p.name === name) || list[0];
  const graph = chosen.graph;
  const mine = jobList.filter((j) => (j.pipeline || "default") === chosen.name);
  const count = (step) => mine.filter((j) => j.step === step).length;
  const nodes = [];
  if (list.length > 1) {
    nodes.push(el("div", { class: "ptabs", role: "tablist", "aria-label": "Pipes" },
      list.map((p) => pipeTab(holder, p.name, p.name, String(jobList.filter((j) => (j.pipeline || "default") === p.name).length) + " jobs"))));
  }
  if (!graph || !Array.isArray(graph.steps)) return nodes.concat([el("div", { class: "notice", text: "This pipe could not be drawn. See Settings for its problems." })]);
  nodes.push(el("p", { class: "sub" },
    chosen.description ? chosen.description + " · " : "",
    `Starts at ${graph.start}. When an edge's max is used up, the job goes to ${graph.escalate_to}.`,
    chosen.file ? el("span", { class: "dim", text: "  " + chosen.file }) : null));
  nodes.push(el("div", { class: "panel pipe-graph" }, dagView(graph, { counts: count, zoomKey: "pipe:" + (project ? project.id : "") + ":" + chosen.name, label: "Pipe " + chosen.name }), dagLegend(false)));
  nodes.push(el("div", { class: "panel" }, el("h2", { text: "Steps" }), el("p", { class: "sub", text: chosen.file && chosen.file !== "built-in" ? "As declared in " + chosen.file : "The built-in pipe" }), stepTable(graph, count)));
  return nodes;
}
function pipeline() {
  if (!state.workspace) return [el("h1", { text: "Pipelines" }), ...pipelineBlock(null, [])];
  return pipelinesView(visibleProjects(), pipelineRoute(location.hash), {
    query: state.query,
    jobCount: () => 0, // a project's row carries no jobs: the Jobs page reads them itself
    label: projectLabel,
    rerender: render,
    filesClosed: !filesOpen(),
    openFiles: () => setFilesOpen(true),
  });
}
// The second sidebar: the factory/ folder of each shown project on Pipelines, or a job's files. Closed with its button.
const FILES_KEY = "mfactory.files.open";
function filesOpen() {
  return prefs.get(FILES_KEY, false) === true; // closed until a person opens it
}
function setFilesOpen(open) {
  prefs.set(FILES_KEY, open);
  render();
  const target = document.querySelector(open ? "[data-focus='files-close']" : "[data-focus='files-open']");
  if (target) target.focus({ preventScroll: true });
}
function paintFiles(view) {
  const side = document.getElementById("side2");
  if (!side) return;
  const job = view === "jobs" ? jobsRoute(location.hash) : null;
  const onJob = !!(job && job.kind === "job");
  const onPipe = view === "pipeline" && state.workspace;
  const on = (onPipe || onJob) && filesOpen();
  document.documentElement.classList.toggle("side2-on", !!on);
  side.hidden = !on;
  if (!on) { side.replaceChildren(); return; }
  const active = document.activeElement;
  const token = active && side.contains(active) ? focusToken(active) : "";
  const scroll = side.scrollTop;
  const close = () => setFilesOpen(false);
  side.replaceChildren(...(onJob
    ? jobFilesSidebar(job.id, close)
    : filesSidebar(visibleProjects(), pipelineRoute(location.hash), { label: projectLabel, close })));
  side.scrollTop = scroll;
  bindShellResize();
  if (token) restoreFocus(side, token);
}

// ---- people and trackers ----
// A project's tracker, as index.json describes it. Empty for a project whose core is older than trackers.
function trackerInfo(projectId) {
  const own = projectId && state.workspace ? state.projects.find((item) => item.id === projectId) : null;
  if (own && own.tracker && own.tracker.kind) return own.tracker;
  if (state.index && state.index.tracker) return state.index.tracker;
  for (const project of visibleProjects()) {
    if (project.tracker && project.tracker.kind) return project.tracker;
  }
  return {};
}
// Which tracker holds an issue: the job says so, or the key's shape does (a number is GitHub's).
function trackerOfKey(key, tracker) {
  if (tracker === "github" || tracker === "jira") return tracker;
  return /^#?\d+$/.test(String(key == null ? "" : key)) ? "github" : "jira";
}
// A person as the page shows them: a GitHub login gets "@"; Jira knows people by name, or by an account id.
// With an issue's key the issue's own tracker decides, so a project with both trackers names each right.
function person(login, name, projectId, key, tracker) {
  if (name) return String(name);
  const text = String(login || "");
  const kind = key !== undefined && key !== null ? trackerOfKey(key, tracker) : trackerInfo(projectId).kind;
  return kind === "jira" ? text : "@" + text;
}
// A human step's `who` as text: a role, logins, or a table of logins per tracker.
function whoText(who) {
  if (Array.isArray(who)) return who.join(", ");
  if (who && typeof who === "object") {
    return Object.keys(who).map((kind) => kind + ": " + (Array.isArray(who[kind]) ? who[kind].join(", ") : String(who[kind]))).join(" · ");
  }
  return who ? String(who) : "";
}

function projects() {
  if (!state.workspace) {
    return [el("h1", { text: "Projects" }), el("div", { class: "notice", text: "This server shows one project. Projects come from a home repository: run the platform with docker compose up in one, or set MFACTORY_HOME." })];
  }
  return projectsView(state.projects, state.homeProblems, {
    rerender: render,
  });
}
// Agents and Evals read /api/v1/agents and /api/v1/evals themselves; they need no project.
function agents() {
  return agentsView(agentRoute(location.hash), { query: state.query, rerender: render });
}
function evals() {
  return evalsView(evalRoute(location.hash), { query: state.query, rerender: render });
}
// Jobs read /api/v1/jobs themselves too: the jobs of every project, kept by the platform in its database.
function jobsPage() {
  const setFilter = (filter) => { state.jobFilter = filter; prefs.set("mfactory.jobs.filter", filter); render(); };
  return jobListView(jobsRoute(location.hash), { query: state.query, filter: state.jobFilter || "all", setFilter, rerender: render });
}
function pipeProblems() {
  // Each project whose pipes have problems, with its label when the workspace has more than one.
  if (!state.workspace) {
    const problems = (state.pipelines && state.pipelines.problems) || [];
    return problems.length ? [{ who: "", problems }] : [];
  }
  return visibleProjects()
    .map((project) => ({ who: state.projects.length > 1 ? projectLabel(project) : "", problems: (project.pipelines && project.pipelines.problems) || [] }))
    .filter((found) => found.problems.length);
}
function pipeBanner(view) {
  const found = pipeProblems();
  if (!found.length) return null;
  const total = found.reduce((sum, item) => sum + item.problems.length, 0);
  const first = found[0];
  return el("div", { class: "banner bad", "aria-label": "Pipe problems" },
    el("div", {}, el("strong", { text: total + " pipe problem" + (total === 1 ? "" : "s") }),
      el("span", { text: ". A pipe with a problem does not run." })),
    el("div", { class: "mono wrap dim", text: (first.who ? first.who + ": " : "") + first.problems[0] }));
}
// Settings is the connections page.
// The page of Settings that is open: "connections", "users", "teams", "desks", "budgets" or "audit".
function settingsPage(hash = location.hash) {
  const page = hash.replace(/^#\/?/, "").split("/")[1];
  return ["users", "teams", "desks", "budgets", "audit"].includes(page) ? page : "connections";
}
// Settings pages with their own data. They redraw themselves, so the timed refresh leaves their forms alone.
function peoplePage() {
  return route().view === "user" || (route().view === "config" && settingsPage() !== "connections");
}
// The page of User settings that is open: "profile", "password" or "tokens".
function userPage() {
  const page = location.hash.replace(/^#\/?/, "").split("/")[1];
  return ["password", "tokens"].includes(page) ? page : "profile";
}
function configView() {
  const page = settingsPage();
  const content = page === "users" ? usersView(render)
    : page === "teams" ? teamsView(render, !!currentUser?.org_admin)
    : page === "desks" ? desksView(render)
    : page === "budgets" ? budgetsView(render, !currentUser || !!currentUser.org_admin)
    : page === "audit" ? auditView(render)
    : connectionsView(render, !currentUser || !!currentUser.org_admin);
  return [el("h1", { text: "Settings" }), ...content];
}

// ---- shell ----
function route() {
  const parts = location.hash.replace(/^#\/?/, "").split("/").filter((part) => part.length);
  const view = ["board", "pipeline", "jobs", "overview", "config", "user", "planner", "projects", "agents", "evals", "policies"].includes(parts[0]) ? parts[0] : "overview";
  // Account was a page of Settings: an old link to it opens the profile.
  if (view === "config" && parts[1] === "account") return { view: "user", project: null, id: null };
  if (view === "jobs" && state.workspace && parts.length >= 3) {
    return { view, project: decodeURIComponent(parts[1]), id: decodeURIComponent(parts[2]) };
  }
  return { view, project: null, id: view === "jobs" && parts[1] ? decodeURIComponent(parts[1]) : null };
}
function connectionLabel() {
  const loaded = state.workspace ? state.projects.length > 0 : !!state.index;
  if (state.error && !loaded) return "not connected";
  if (state.error || (state.workspace && state.queueStale)) return "stale";
  if (state.workspace) return state.projects.length ? "live" : "connecting";
  if (!state.index) return "connecting";
  return "live";
}
function connectionShown(label) {
  if (label === "live") return "Online";
  if (label === "stale") return "Stale";
  if (label === "not connected") return "Offline";
  if (label === "connecting") return "Connecting";
  return label;
}
function paintLive() {
  paintAges();
  const live = document.getElementById("live");
  if (!live) return;
  const loaded = state.workspace ? state.projects.length > 0 : !!state.index;
  const lost = !!(state.error && !loaded);
  const stale = !lost && !!(state.error || (state.workspace && state.queueStale));
  live.className = "live" + (lost ? " stale" : stale ? " warn" : "");
  const label = connectionLabel();
  const status = document.getElementById("live-status");
  const clock = document.getElementById("clock");
  if (status) status.textContent = connectionShown(label);
  if (clock) clock.textContent = label === "live" ? new Date().toLocaleTimeString() : "";
}
function workspaceFoot() {
  const projects = visibleProjects();
  const versions = [...new Set(projects.map((project) => project.version).filter((version) => version))];
  const tools = [...new Set(projects.flatMap((project) => project.tools || []))];
  const shown = state.appVersion ? versionLabel(state.appVersion) : (versions.length ? "v" + versions.join(", ") : "");
  const bits = ["factory" + (shown ? " " + shown : "")];
  if (tools.length) bits.push(tools.join(", "));
  return bits.join(" · ");
}
function paintSide() {
  const node = document.getElementById("side-ver");
  if (node) node.textContent = state.appVersion ? versionLabel(state.appVersion) : "";
}
function loadingSkeleton() {
  const block = (cls) => el("div", { class: "skel " + cls });
  return [el("div", { class: "skeleton", "aria-busy": "true", "aria-label": "Loading" },
    block("skel-title"),
    el("div", { class: "desk-board" }, block("skel-panel"), block("skel-panel"), block("skel-panel"), block("skel-panel"), block("skel-panel")))];
}
function render() {
  paintSide();
  const { view } = route();
  document.querySelectorAll("[data-view]").forEach((a) => {
    // A link can stand for more than one view: the Agents entry is current on the Evals page too.
    const views = (a.dataset.views || a.dataset.view).split(" ");
    const current = views.includes(view);
    // In the Settings flyout only the open page's link is current.
    const other = a.dataset.page && a.dataset.page !== settingsPage();
    if (current && !other) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
  paintLive();
  const target = document.getElementById("view");
  const active = document.activeElement;
  const inside = !!(active && target.contains(active));
  const token = inside ? focusToken(active) : "";
  const keep = inside ? null : active;
  const scrollers = ".joblist, .file, .issue-text, .filelist, .yaml";
  const scroll = [...target.querySelectorAll(scrollers)].map((n) => n.scrollTop);
  // The board has lanes per Jira board: each keeps its own scroll, by key.
  const keyed = new Map([...target.querySelectorAll("[data-scroll-key]")].map((n) => [n.getAttribute("data-scroll-key"), [n.scrollLeft, n.scrollTop]]));
  let content;
  const ready = state.workspace ? !state.error || state.projects.length : !!(state.index && state.graph);
  if (!ready) {
    content = state.error
      ? [el("h1", { text: "factory" }), el("div", { class: "notice" },
        el("span", {}, "The dashboard's data could not be loaded: ", el("code", { text: state.error }), ". Start it with ", el("code", { text: "docker compose up -d" }), "."))]
      : loadingSkeleton();
    document.getElementById("foot-right").textContent = "";
  } else if (state.workspace) {
    document.getElementById("foot-right").textContent = workspaceFoot();
    document.title = "factory";
    content = view === "pipeline" ? pipeline() : view === "jobs" ? jobsPage() : view === "overview" ? overview() : view === "config" ? configView() : view === "user" ? accountView(render, userPage()) : view === "planner" ? plannerView() : view === "projects" ? projects() : view === "agents" ? agents() : view === "evals" ? evals() : view === "policies" ? policiesView(render) : board();
  } else {
    document.getElementById("foot-right").textContent = `factory ${state.appVersion ? versionLabel(state.appVersion) : state.index.version} · ${state.index.tools.join(", ")}`;
    document.title = `factory · ${state.index.repo}`;
    content = view === "pipeline" ? pipeline() : view === "jobs" ? jobsPage() : view === "overview" ? overview() : view === "config" ? configView() : view === "user" ? accountView(render, userPage()) : view === "planner" ? plannerView() : view === "projects" ? projects() : view === "agents" ? agents() : view === "evals" ? evals() : view === "policies" ? policiesView(render) : board();
  }
  const banners = ready ? [homeBanner(state.homeProblems, view), pipeBanner(view)].filter(Boolean) : [];
  if (banners.length) content = [...banners, ...content];
  paintFiles(ready ? view : "");
  target.replaceChildren(...content);
  [...target.querySelectorAll(scrollers)].forEach((n, i) => { if (scroll[i]) n.scrollTop = scroll[i]; });
  target.querySelectorAll("[data-scroll-key]").forEach((n) => {
    const kept = keyed.get(n.getAttribute("data-scroll-key"));
    if (kept) { n.scrollLeft = kept[0]; n.scrollTop = kept[1]; }
  });
  if (state.openIssue && state.openIssue.focus) {
    const close = target.querySelector("[data-close]");
    if (close) close.focus();
    state.openIssue.focus = false;
  } else if (token) {
    restoreFocus(target, token);
  } else if (keep && keep !== document.body) keep.focus({ preventScroll: true });
  bindFilePanes(target);
}
async function load(path) {
  const res = await fetch(path, { cache: "no-store" });
  const data = await res.json();
  if (!res.ok) throw new Error(data.error || res.status);
  return data;
}
function focusToken(node) {
  const marked = node && node.closest ? node.closest("[data-focus]") : null;
  return marked ? marked.getAttribute("data-focus") || "" : "";
}
function restoreFocus(root, token) {
  const nodes = root.querySelectorAll("[data-focus]");
  for (const node of nodes) {
    if (node.getAttribute("data-focus") === token) {
      node.focus({ preventScroll: true });
      // A redrawn text box gets its cursor back at the end, so typing carries on where it was.
      if (node instanceof HTMLInputElement && /^(text|search)$/.test(node.type)) node.setSelectionRange(node.value.length, node.value.length);
      return;
    }
  }
}
let probed = false;
let queueTimer = null;
let feedTimer = null;
async function refreshQueue() {
  if (!state.workspace) return;
  try {
    const body = await load("/queue.json");
    const rows = body.rows || [];
    const errors = body.errors || [];
    const changed = JSON.stringify([rows, errors]) !== JSON.stringify([state.queueRows, state.queueErrors]);
    state.queueRows = rows;
    state.queueErrors = errors;
    state.queueStale = false;
    if (changed) state.queueStamp += 1;
    if (changed) render();
    else paintLive();
  } catch (error) {
    state.queueStale = true;
    render();
  }
}
async function refreshWorkspace() {
  const body = await load("/projects.json");
  const next = body.projects || [];
  const plan = body.plan_usage || null;
  const problems = body.problems || [];
  const changed = JSON.stringify([next, plan, problems]) !== JSON.stringify([state.projects, state.planUsage, state.homeProblems]);
  state.projects = next;
  state.planUsage = plan;
  state.homeProblems = problems;
  if (changed) state.projectsStamp += 1;
  const hadError = state.error;
  state.error = null;
  // An open connection form, or a job form being typed in, is never redrawn under the cursor; the page catches up once it closes.
  const editing = peoplePage() || (route().view === "config" && isEditingConnection()) || (route().view === "jobs" && isEditingJob());
  if (!editing && (changed || hadError || route().view === "config")) {
    render();
  } else {
    paintLive();
  }
}
async function refreshSingle() {
  const [index, graph] = await Promise.all([load("jobs/index.json"), load("jobs/graph.json")]);
  const changed = JSON.stringify([graph, index.plan_usage]) !== JSON.stringify([state.graph, state.planUsage]);
  state.index = index; state.graph = graph; state.planUsage = index.plan_usage || null;
  const hadError = state.error; state.error = null;
  if (route().view === "config" || !state.config) state.config = await load("jobs/config.json");
  if (route().view === "config" || !state.pipelines) {
    try { state.pipelines = await load("jobs/pipelines.json"); } catch (error) { state.pipelines = state.pipelines || { pipelines: [] }; }
  }
  // Re-drawing only on change keeps selections and scroll positions while you read.
  // An open connection form, or a job form being typed in, is never redrawn under the cursor; the page catches up once it closes.
  const editing = peoplePage() || (route().view === "config" && isEditingConnection()) || (route().view === "jobs" && isEditingJob());
  if (!editing && (changed || hadError || route().view === "config")) {
    render();
  } else paintLive();
}
async function tryProjects() {
  // false: this server has no workspace. null: try again next tick. object: the workspace.
  try {
    const res = await fetch("/projects.json", { cache: "no-store" });
    if (res.status === 404) return false;
    if (!res.ok) return null;
    const body = await res.json();
    if (!body || !Array.isArray(body.projects)) return false;
    return body;
  } catch (error) {
    return null;
  }
}
async function refresh() {
  try {
    if (!state.workspace && !probed) {
      const found = await tryProjects();
      if (found === null) return;
      if (found) {
        probed = true;
        state.workspace = true;
        state.projects = found.projects;
        state.planUsage = found.plan_usage || null;
        state.homeProblems = found.problems || [];
        state.error = null;
        render();
        refreshQueue();
        refreshFeeds(false);
        if (!queueTimer) queueTimer = setInterval(refreshQueue, QUEUE_MS);
        startFindings(() => { if (["planner", "overview"].includes(route().view)) render(); });
        if (!feedTimer) feedTimer = setInterval(() => refreshFeeds(false), FEED_TICK_MS);
        return;
      }
      probed = true;
    }
    if (state.workspace) {
      await refreshWorkspace();
      return;
    }
    await refreshSingle();
  } catch (e) {
    state.error = String(e.message || e);
    render();
  }
}
/* boot */
let started = false;
// The signed-in user, or null where there is no sign-in.
let currentUser: User | null = null;
export function start(user: User | null = null) {
  if (started) return;
  started = true;
  currentUser = user;
  const SIDE_KEY = "mfactory.side.open";
  function sideOpen() {
    return prefs.get(SIDE_KEY, true) !== false;
  }
  function applySide() {
    const open = sideOpen();
    document.documentElement.classList.toggle("side-closed", !open);
    const button = document.getElementById("side-toggle");
    if (!button) return;
    button.setAttribute("aria-expanded", open ? "true" : "false");
    button.setAttribute("aria-label", open ? "Close sidebar" : "Open sidebar");
  }
  applySide();
  bindShellResize();
  document.getElementById("side-toggle").addEventListener("click", () => {
    prefs.set(SIDE_KEY, !sideOpen());
    applySide();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && state.jiraPicker) { e.preventDefault(); closePicker(); }
    else if (e.key === "Escape" && state.openIssue && onBoard()) closeIssue();
  });
  window.addEventListener("hashchange", (e) => {
    // What a people page loaded and typed is dropped on leaving it, so coming back reads it again.
    if (settingsPage(new URL(e.oldURL).hash) !== settingsPage() || route().view !== "config") {
      resetUsers();
      resetTeams();
      resetDesks();
      resetBudgets();
      resetAudit();
      resetAccount();
    }
    // A page's search box filters that page only: leaving the page clears it.
    if (new URL(e.oldURL).hash.split("/")[1] !== location.hash.split("/")[1]) state.query = "";
    if (route().view === "config") refresh();
    if (state.jiraPicker && !onBoard()) { state.jiraPicker = null; renderPicker(); }
    render();
    refreshFeeds(false);
  });
  if (typeof matchMedia !== "undefined") matchMedia("(max-width: 700px)").addEventListener("change", () => render());
  render();
  refresh();
  void appVersion().then((version) => {
    if (!version) return;
    state.appVersion = version;
    paintSide();
    const foot = document.getElementById("foot-right");
    if (!foot || !foot.textContent) return;
    if (state.workspace) foot.textContent = workspaceFoot();
    else if (state.index) foot.textContent = `factory ${versionLabel(state.appVersion)} · ${state.index.tools.join(", ")}`;
  });
  setInterval(refresh, REFRESH_MS);
  // A deploy or an eval run made from the command line shows on an open Agents or Evals page,
  // and a job a worker moved, or one made by another person, on the Jobs page.
  setInterval(() => {
    const view = route().view;
    if (view === "agents" || view === "evals" || view === "policies") refreshAgentData();
    if (view === "jobs" || view === "overview") refreshJobData();
  }, REFRESH_MS);
  setInterval(paintLive, 1000);
}
