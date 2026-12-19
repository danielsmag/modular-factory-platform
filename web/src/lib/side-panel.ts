// A panel beside a page's content, as Airflow 3 opens a task's details: it takes part of the width, so the page stays
// in view and clickable, and it can sit on the right or the left, grow to fill the page, and be dragged wider or narrower.
// Where it sits and how wide it is stay in this browser.
import { bindWidthGrip, storedWidth } from "./pane-resize";
import { el } from "./dom";

export type Dock = "left" | "right";

const DOCK_KEY = "mfactory.panel.dock";
const WIDTH_KEY = "mfactory.panel.width";
const WIDTH_MIN = 360;
const WIDTH_DEFAULT = 540;
const WIDTH_VAR = "--panel-w";

let maximized = false;

export function panelDock(): Dock {
  try {
    return localStorage.getItem(DOCK_KEY) === "left" ? "left" : "right";
  } catch {
    return "right";
  }
}

export function setPanelDock(dock: Dock): void {
  try {
    localStorage.setItem(DOCK_KEY, dock);
  } catch {
    /* storage can be missing */
  }
}

export const panelMaximized = (): boolean => maximized;
export function setPanelMaximized(on: boolean): void {
  maximized = on;
}

const widthMax = (): number => Math.max(WIDTH_MIN, Math.round(window.innerWidth * 0.8));

type Frame = {
  /** What the panel is about, for assistive technology. */
  label: string;
  /** The head's left side: its name, its pills, a picker. */
  head: (Node | string | null)[];
  body: Node[];
  close: () => void;
  /** Draw the page again after the panel moved or changed size. */
  redraw: () => void;
};

/** The class the page's layout takes for the panel's place: where it is, and whether it fills the page. */
export const layoutClass = (): string => `job-layout dock-${panelDock()}${maximized ? " max" : ""}`;

let closing: (() => void) | null = null;
let listening = false;

/** Escape closes the panel, unless a box is being typed in. Registered once; each draw says what closing does. */
function closeOnEscape(close: () => void): void {
  closing = close;
  if (listening) return;
  listening = true;
  document.addEventListener("keydown", (ev) => {
    const at = ev.target;
    const typing = at instanceof HTMLInputElement || at instanceof HTMLTextAreaElement || at instanceof HTMLSelectElement;
    if (ev.key === "Escape" && !typing && closing && !ev.defaultPrevented) closing();
  });
}

/** No panel is open: Escape closes nothing. Called by each draw that has none, and when the reader leaves the Jobs pages. */
export function noPanel(): void {
  closing = null;
}

window.addEventListener("hashchange", () => {
  if (!location.hash.startsWith("#/jobs/")) noPanel();
});

function control(label: string, glyph: string, press: () => void, pressed: boolean | null = null): HTMLElement {
  return el("button", {
    type: "button", class: "sp-btn", title: label, "aria-label": label, "aria-pressed": pressed === null ? null : String(pressed),
    "data-focus": `panel:${label}`, onclick: press,
  }, el("span", { "aria-hidden": "true", text: glyph }));
}

/** The panel: a head with its controls, and a body that scrolls. */
export function sidePanel(frame: Frame): HTMLElement {
  const dock = panelDock();
  document.documentElement.style.setProperty(WIDTH_VAR, `${storedWidth(WIDTH_KEY, WIDTH_DEFAULT, WIDTH_MIN, widthMax())}px`);
  const grip = el("div", {
    class: "panel-grip", role: "separator", tabindex: 0, "aria-orientation": "vertical", "aria-label": "Resize the panel", title: "Drag to resize. Double click to reset.",
  });
  bindWidthGrip(grip, { cssVar: WIDTH_VAR, key: WIDTH_KEY, min: WIDTH_MIN, max: widthMax(), fromRight: dock === "left", fallback: WIDTH_DEFAULT });
  closeOnEscape(frame.close);
  return el("aside", { class: `side-panel dock-${dock}${maximized ? " max" : ""}`, "aria-label": frame.label },
    grip,
    el("div", { class: "sp-head" },
      el("div", { class: "sp-title" }, ...frame.head),
      el("div", { class: "sp-controls" },
        control(dock === "right" ? "Dock to the left" : "Dock to the right", dock === "right" ? "⇤" : "⇥", () => {
          setPanelDock(dock === "right" ? "left" : "right");
          frame.redraw();
        }),
        control(maximized ? "Restore the panel" : "Maximize the panel", maximized ? "⤡" : "⤢", () => {
          maximized = !maximized;
          frame.redraw();
        }, maximized),
        control("Close the panel", "✕", () => {
          maximized = false;
          frame.close();
        }))),
    ...frame.body);
}
