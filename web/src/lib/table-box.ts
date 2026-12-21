// A table in a box, with its bar on top as in Lens: the title and count on the left, a search box and filter
// dropdowns on the right. What the filters hold is kept per box id, so a redraw keeps them.
import { el, svg } from "./dom";

export type Pick<T> = { key: string; label: string; all: string; values: (item: T) => string[] };
export type BoxSpec<T> = {
  id: string;
  title: string;
  items: T[];
  /** The text the search box looks in. */
  text: (item: T) => string;
  picks?: Pick<T>[];
  empty: string;
  table: (shown: T[]) => HTMLElement;
  rerender: () => void;
};
type BoxState = { query: string; picks: Record<string, string> };
const boxes = new Map<string, BoxState>();

function boxState(id: string): BoxState {
  let have = boxes.get(id);
  if (!have) boxes.set(id, (have = { query: "", picks: {} }));
  return have;
}

export function searchIcon(): SVGElement {
  return svg("svg", { class: "tbox-icon", viewBox: "0 0 24 24", fill: "none", stroke: "currentColor", "stroke-width": "2", "aria-hidden": "true" },
    svg("circle", { cx: "11", cy: "11", r: "7" }), svg("path", { d: "m20 20-3.5-3.5" }));
}

/** The box: a bar with the title, the count, the search and the filters; the table, or a line, below it. */
export function tableBox<T>(spec: BoxSpec<T>): HTMLElement {
  const st = boxState(spec.id);
  const picks = (spec.picks ?? []).map((pick) => ({ pick, options: [...new Set(spec.items.flatMap(pick.values))].sort((a, b) => a.localeCompare(b)) }))
    .filter((entry) => entry.options.length);
  const q = st.query.trim().toLowerCase();
  const shown = spec.items.filter((item) =>
    (!q || spec.text(item).toLowerCase().includes(q))
    && picks.every(({ pick }) => !st.picks[pick.key] || pick.values(item).includes(st.picks[pick.key])));
  const active = q !== "" || picks.some(({ pick }) => st.picks[pick.key]);
  const count = shown.length === spec.items.length ? String(spec.items.length) : `${shown.length} of ${spec.items.length}`;
  const tools = spec.items.length ? el("div", { class: "tbox-tools" },
    el("label", { class: "tbox-search" }, searchIcon(),
      el("input", {
        type: "search", class: "tbox-input", placeholder: "Search", value: st.query, "aria-label": `Search ${spec.title.toLowerCase()}`,
        "data-focus": `tbox:${spec.id}:search`,
        oninput: (e: Event) => { st.query = (e.target as HTMLInputElement).value; spec.rerender(); },
      })),
    picks.map(({ pick, options }) => el("select", {
      class: "tbox-select", "aria-label": pick.label, title: pick.label, "data-focus": `tbox:${spec.id}:${pick.key}`,
      onchange: (e: Event) => { st.picks[pick.key] = (e.target as HTMLSelectElement).value; spec.rerender(); },
    }, el("option", { value: "", text: pick.all, selected: !st.picks[pick.key] }),
    options.map((value) => el("option", { value, text: value, selected: st.picks[pick.key] === value })))),
    active ? el("button", {
      type: "button", class: "btn tbox-clear", text: "Clear",
      onclick: () => { st.query = ""; st.picks = {}; spec.rerender(); },
    }) : null) : null;
  const body = !spec.items.length ? el("p", { class: "dim tbox-note", text: spec.empty })
    : shown.length ? spec.table(shown) : el("p", { class: "dim tbox-note", text: "Nothing matches these filters." });
  return el("section", { class: "panel flush tbox", "aria-label": spec.title },
    el("div", { class: "tbox-bar" },
      el("h3", { class: "tbox-title" }, spec.title, el("span", { class: "dim bundle-count", text: count })),
      tools),
    body);
}
