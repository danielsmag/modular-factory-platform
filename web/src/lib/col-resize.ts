// Drag a column's right border and keep the width in this browser.

function readMap(key: string): Record<string, number> {
  try {
    const raw = JSON.parse(localStorage.getItem(key) || "{}") as Record<string, unknown>;
    const out: Record<string, number> = {};
    for (const [name, value] of Object.entries(raw)) {
      if (typeof value === "number" && Number.isFinite(value)) out[name] = value;
    }
    return out;
  } catch {
    return {};
  }
}

function writeMap(key: string, widths: Record<string, number>): void {
  try {
    localStorage.setItem(key, JSON.stringify(widths));
  } catch {
    // the width then lasts only as long as the page
  }
}

function clamp(n: number, min: number, max: number): number {
  return Math.min(max, Math.max(min, n));
}

export type EdgeGrip = {
  min: number;
  max: number;
  /** Called while dragging and when the drag ends, with the width in pixels. */
  onWidth: (width: number) => void;
  /** Double click: put the width back. */
  onReset: () => void;
};

/** Drag the grip on a column's right edge, or press an arrow key, to size it. */
export function bindEdgeGrip(grip: HTMLElement, host: HTMLElement, o: EdgeGrip): void {
  const set = (width: number): number => {
    const w = clamp(width, o.min, o.max);
    o.onWidth(w);
    grip.setAttribute("aria-valuenow", String(Math.round(w)));
    return w;
  };
  grip.setAttribute("aria-valuemin", String(o.min));
  grip.setAttribute("aria-valuemax", String(o.max));
  grip.addEventListener("pointerdown", (ev: PointerEvent) => {
    if (ev.button !== 0) return;
    ev.preventDefault();
    ev.stopPropagation();
    const startW = host.getBoundingClientRect().width;
    const startX = ev.clientX;
    const widthAt = (e: PointerEvent): number => startW + (e.clientX - startX);
    const move = (e: PointerEvent): void => {
      set(widthAt(e));
    };
    const stop = (e: PointerEvent): void => {
      grip.classList.remove("on");
      document.body.style.userSelect = "";
      try {
        grip.releasePointerCapture(e.pointerId);
      } catch {
        // already released
      }
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", stop);
      set(widthAt(e));
    };
    grip.classList.add("on");
    document.body.style.userSelect = "none";
    try {
      grip.setPointerCapture(ev.pointerId);
    } catch {
      // capture can fail; window listeners still drag
    }
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", stop);
  });
  grip.addEventListener("keydown", (ev: KeyboardEvent) => {
    const now = host.getBoundingClientRect().width;
    const step = ev.shiftKey ? 64 : 16;
    let next: number;
    if (ev.key === "ArrowRight") next = now + step;
    else if (ev.key === "ArrowLeft") next = now - step;
    else if (ev.key === "Home") next = o.min;
    else if (ev.key === "End") next = o.max;
    else return;
    ev.preventDefault();
    set(next);
  });
  grip.addEventListener("dblclick", (ev: Event) => {
    ev.preventDefault();
    ev.stopPropagation();
    o.onReset();
  });
  grip.addEventListener("click", (ev: Event) => ev.stopPropagation());
}

export function storedWidths(key: string): Record<string, number> {
  return readMap(key);
}

export function storeWidths(key: string, widths: Record<string, number>): void {
  writeMap(key, widths);
}

export function makeGrip(cls: string, label: string): HTMLElement {
  const grip = document.createElement("div");
  grip.className = cls;
  grip.tabIndex = 0;
  grip.setAttribute("role", "separator");
  grip.setAttribute("aria-orientation", "vertical");
  grip.setAttribute("aria-label", label);
  return grip;
}
