// Drag the shell borders: the two sidebars left and right, a file pane up and down.
// Sizes stay in this browser, as the open/closed sidebar already does.

const SIDE_W = "mfactory.side.width";
const SIDE2_W = "mfactory.files.width";
const FILE_H = "mfactory.file.height";
const SIDE_MIN = 160;
const SIDE_MAX = 420;
const SIDE2_MIN = 160;
const SIDE2_MAX = 480;
const FILE_MIN = 180;
const FILE_MAX = 1200;

function readNum(key: string, fallback: number): number {
  try {
    const raw = localStorage.getItem(key);
    if (raw === null) return fallback;
    const n = Number(JSON.parse(raw));
    return Number.isFinite(n) ? n : fallback;
  } catch {
    return fallback;
  }
}

function writeNum(key: string, value: number): void {
  try {
    localStorage.setItem(key, JSON.stringify(value));
  } catch {
    /* storage can be missing */
  }
}

function clamp(n: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, n));
}

function applySizes(): void {
  const root = document.documentElement;
  root.style.setProperty("--side-w", `${clamp(readNum(SIDE_W, 248), SIDE_MIN, SIDE_MAX)}px`);
  root.style.setProperty("--side2-w", `${clamp(readNum(SIDE2_W, 248), SIDE2_MIN, SIDE2_MAX)}px`);
  const fileH = readNum(FILE_H, 0);
  if (fileH) root.style.setProperty("--file-h", `${clamp(fileH, FILE_MIN, FILE_MAX)}px`);
}

export type WidthGrip = {
  cssVar: string;
  key: string;
  min: number;
  max: number;
  /** True when the grip is on the right edge of what it sizes, so dragging right makes it wider. */
  fromRight: boolean;
  /** What a double click goes back to. */
  fallback: number;
};

/** A stored width, kept between `min` and `max`. */
export function storedWidth(key: string, fallback: number, min: number, max: number): number {
  return clamp(readNum(key, fallback), min, max);
}

/** Drag the grip, or press an arrow key on it, to size what it sits on; a double click puts the width back. */
export function bindWidthGrip(grip: HTMLElement, o: WidthGrip): void {
  const root = document.documentElement;
  const set = (width: number): number => {
    const w = clamp(width, o.min, o.max);
    root.style.setProperty(o.cssVar, `${w}px`);
    grip.setAttribute("aria-valuenow", String(Math.round(w)));
    return w;
  };
  grip.setAttribute("aria-valuemin", String(o.min));
  grip.setAttribute("aria-valuemax", String(o.max));
  grip.addEventListener("pointerdown", (ev: PointerEvent) => {
    if (ev.button !== 0) return;
    ev.preventDefault();
    const host = grip.parentElement;
    const startW = host ? host.getBoundingClientRect().width : readNum(o.key, o.fallback);
    const startX = ev.clientX;
    const widthAt = (e: PointerEvent): number => startW + (o.fromRight ? e.clientX - startX : startX - e.clientX);
    const move = (e: PointerEvent): void => {
      set(widthAt(e));
    };
    const stop = (e: PointerEvent): void => {
      grip.classList.remove("on");
      document.body.style.userSelect = "";
      try { grip.releasePointerCapture(e.pointerId); } catch { /* already released */ }
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", stop);
      writeNum(o.key, set(widthAt(e)));
    };
    grip.classList.add("on");
    document.body.style.userSelect = "none";
    try { grip.setPointerCapture(ev.pointerId); } catch { /* capture can fail; window listeners still drag */ }
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", stop);
  });
  grip.addEventListener("keydown", (ev: KeyboardEvent) => {
    const host = grip.parentElement;
    const now = host ? host.getBoundingClientRect().width : o.fallback;
    const step = ev.shiftKey ? 64 : 16;
    const wider = o.fromRight ? "ArrowRight" : "ArrowLeft";
    const narrower = o.fromRight ? "ArrowLeft" : "ArrowRight";
    let next: number;
    if (ev.key === wider) next = now + step;
    else if (ev.key === narrower) next = now - step;
    else if (ev.key === "Home") next = o.min;
    else if (ev.key === "End") next = o.max;
    else return;
    ev.preventDefault();
    writeNum(o.key, set(next));
  });
  grip.addEventListener("dblclick", () => {
    writeNum(o.key, set(o.fallback));
  });
}

function bindWidth(grip: HTMLElement, cssVar: string, key: string, min: number, max: number, fromRight: boolean): void {
  bindWidthGrip(grip, { cssVar, key, min, max, fromRight, fallback: 248 });
}

function ensureGrip(host: HTMLElement, cls: string, label: string): HTMLElement {
  const found = host.querySelector(`:scope > .${cls}`);
  if (found instanceof HTMLElement) return found;
  const grip = document.createElement("div");
  grip.className = cls;
  grip.tabIndex = 0;
  grip.setAttribute("role", "separator");
  grip.setAttribute("aria-orientation", cls.includes("file") ? "horizontal" : "vertical");
  grip.setAttribute("aria-label", label);
  host.append(grip);
  return grip;
}

function attachWidth(host: HTMLElement, cls: string, label: string, cssVar: string, key: string, min: number, max: number): void {
  const had = host.querySelector(`:scope > .${cls}`);
  const grip = ensureGrip(host, cls, label);
  if (!had) bindWidth(grip, cssVar, key, min, max, true);
}

/** Width grips on the two sidebars. Call once the shell is in the document, and again after the files sidebar is redrawn. */
export function bindShellResize(): void {
  applySizes();
  const side = document.getElementById("side");
  const side2 = document.getElementById("side2");
  if (side) attachWidth(side, "side-grip", "Resize sidebar", "--side-w", SIDE_W, SIDE_MIN, SIDE_MAX);
  if (side2) attachWidth(side2, "side2-grip", "Resize files", "--side2-w", SIDE2_W, SIDE2_MIN, SIDE2_MAX);
}

/** Height grip under a file pane. Safe to call after every draw: a pane keeps one grip. */
export function bindFileResize(pane: HTMLElement): void {
  const grip = ensureGrip(pane, "file-grip", "Resize file pane");
  if (grip.dataset.bound === "1") return;
  grip.dataset.bound = "1";
  grip.addEventListener("pointerdown", (ev: PointerEvent) => {
    if (ev.button !== 0) return;
    ev.preventDefault();
    const startH = pane.getBoundingClientRect().height;
    const startY = ev.clientY;
    const move = (e: PointerEvent): void => {
      const height = clamp(startH + (e.clientY - startY), FILE_MIN, FILE_MAX);
      document.documentElement.style.setProperty("--file-h", `${height}px`);
    };
    const stop = (e: PointerEvent): void => {
      grip.classList.remove("on");
      document.body.style.userSelect = "";
      try { grip.releasePointerCapture(e.pointerId); } catch { /* already released */ }
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", stop);
      const height = clamp(startH + (e.clientY - startY), FILE_MIN, FILE_MAX);
      document.documentElement.style.setProperty("--file-h", `${height}px`);
      writeNum(FILE_H, height);
    };
    grip.classList.add("on");
    document.body.style.userSelect = "none";
    try { grip.setPointerCapture(ev.pointerId); } catch { /* capture can fail; window listeners still drag */ }
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", stop);
  });
}

export function bindFilePanes(root: ParentNode = document): void {
  root.querySelectorAll(".file-pane").forEach((node) => {
    if (node instanceof HTMLElement) bindFileResize(node);
  });
}
