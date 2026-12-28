// A table in a box, with its bar on top as in Lens: the title and count on the left, a search box and filter
// dropdowns on the right. What the filters hold is kept per box id, so a redraw keeps them.
import { el, svg } from "./dom";

export type Pick<T> = { key: string; label: string; all: string; values: (item: T) => string[] };
/** A dropdown whose choice the page keeps itself; `keep` applies it. "" is no choice. */
export type Choice = { label: string; all: string; value: string; options: { value: string; text: string }[]; set: (value: string) => void };
export const PAGE_SIZES = [10, 20, 50];
export type BoxSpec<T> = {
  id: string;
  title: string;
  items: T[];
  /** The text the search box looks in. */
  text: (item: T) => string;
  picks?: Pick<T>[];
  choice?: Choice;
  /** More dropdowns whose choice the page keeps. */
  choices?: Choice[];
  /** Reorder the rows that passed the filters, before a page is taken. */
  order?: (items: T[]) => T[];
  /** Show the rows a page at a time, with the size of a page to choose. */
  paged?: boolean;
  /** A filter the page keeps outside the box. The dropdowns still offer what it hides. */
  keep?: (item: T) => boolean;
  empty: string;
  table: (shown: T[]) => HTMLElement;
  rerender: () => void;
};
type BoxState = { query: string; picks: Record<string, string>; page: number; size: number };
const boxes = new Map<string, BoxState>();

function boxState(id: string): BoxState {
  let have = boxes.get(id);
  if (!have) {
    const kept = Number(localStorage.getItem(`mfactory.tbox.${id}.size`));
    boxes.set(id, (have = { query: "", picks: {}, page: 0, size: PAGE_SIZES.includes(kept) ? kept : PAGE_SIZES[0] }));
  }
  return have;
}

/** Under a paged table: the size of a page, which rows these are, and the way to the others. */
function pager(id: string, st: BoxState, total: number, rerender: () => void): HTMLElement {
  const last = Math.max(0, Math.ceil(total / st.size) - 1);
  const turn = (label: string, to: number): HTMLElement => el("button", {
    type: "button", class: "btn", text: label, disabled: to < 0 || to > last, "data-focus": `tbox:${id}:${label}`,
    onclick: () => { st.page = to; rerender(); },
  });
  return el("div", { class: "tbox-pager" },
    el("label", {}, "Rows per page ", el("select", {
      class: "tbox-select", "data-focus": `tbox:${id}:size`,
      onchange: (e: Event) => {
        st.size = Number((e.target as HTMLSelectElement).value);
        st.page = 0;
        localStorage.setItem(`mfactory.tbox.${id}.size`, String(st.size));
        rerender();
      },
    }, PAGE_SIZES.map((size) => el("option", { value: String(size), text: String(size), selected: st.size === size })))),
    el("span", { class: "dim", text: `${st.page * st.size + 1}–${Math.min(total, (st.page + 1) * st.size)} of ${total}` }),
    turn("Previous", st.page - 1),
    turn("Next", st.page + 1));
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
  // A choice the items no longer offer is not applied: its dropdown could not show it.
  const extra = [...(spec.choices ?? []), ...(spec.choice ? [spec.choice] : [])];
  const kept = spec.items.filter((item) =>
    (spec.keep?.(item) ?? true)
    && (!q || spec.text(item).toLowerCase().includes(q))
    && picks.every(({ pick, options }) => !options.includes(st.picks[pick.key]) || pick.values(item).includes(st.picks[pick.key])));
  const shown = spec.order ? spec.order(kept) : kept;
  const active = q !== "" || picks.some(({ pick }) => st.picks[pick.key]) || extra.some((c) => c.value);
  // The rows may have become fewer than the page the reader is on.
  st.page = Math.min(st.page, Math.max(0, Math.ceil(shown.length / st.size) - 1));
  const rows = spec.paged ? shown.slice(st.page * st.size, (st.page + 1) * st.size) : shown;
  const count = shown.length === spec.items.length ? String(spec.items.length) : `${shown.length} of ${spec.items.length}`;
  const tools = spec.items.length ? el("div", { class: "tbox-tools" },
    el("label", { class: "tbox-search" }, searchIcon(),
      el("input", {
        type: "search", class: "tbox-input", placeholder: "Search", value: st.query, "aria-label": `Search ${spec.title.toLowerCase()}`,
        "data-focus": `tbox:${spec.id}:search`,
        oninput: (e: Event) => { st.query = (e.target as HTMLInputElement).value; st.page = 0; spec.rerender(); },
      })),
    picks.map(({ pick, options }) => el("select", {
      class: "tbox-select", "aria-label": pick.label, title: pick.label, "data-focus": `tbox:${spec.id}:${pick.key}`,
      onchange: (e: Event) => { st.picks[pick.key] = (e.target as HTMLSelectElement).value; st.page = 0; spec.rerender(); },
    }, el("option", { value: "", text: pick.all, selected: !st.picks[pick.key] }),
    options.map((value) => el("option", { value, text: value, selected: st.picks[pick.key] === value })))),
    extra.map((choice, i) => el("select", {
      class: "tbox-select", "aria-label": choice.label, title: choice.label, "data-focus": `tbox:${spec.id}:choice:${i}`,
      onchange: (e: Event) => { st.page = 0; choice.set((e.target as HTMLSelectElement).value); },
    }, el("option", { value: "", text: choice.all, selected: !choice.value }),
    choice.options.map(({ value, text }) => el("option", { value, text, selected: choice.value === value })))),
    active ? el("button", {
      type: "button", class: "btn tbox-clear", text: "Clear",
      onclick: () => {
        st.query = "";
        st.picks = {};
        st.page = 0;
        extra.forEach((c) => c.set(""));
        spec.rerender();
      },
    }) : null) : null;
  const body = !spec.items.length ? el("p", { class: "dim tbox-note", text: spec.empty })
    : shown.length ? spec.table(rows) : el("p", { class: "dim tbox-note", text: "Nothing matches these filters." });
  return el("section", { class: "panel flush tbox", "aria-label": spec.title },
    el("div", { class: "tbox-bar" },
      el("h3", { class: "tbox-title" }, spec.title, el("span", { class: "dim tbox-count", text: count })),
      tools),
    body,
    spec.paged && shown.length ? pager(spec.id, st, shown.length, spec.rerender) : null);
}
