// Everything the dashboard shows may come from a GitHub issue, so no markup is ever built from
// strings: nodes are created one by one and text goes in as text.
const SVG_NS = "http://www.w3.org/2000/svg";

type Kid = Node | string | number | null | undefined | false | readonly Kid[];
type Props = Record<string, unknown> | null | undefined;

function flat(kids: readonly Kid[]): (Node | string | number)[] {
  const out: (Node | string | number)[] = [];
  for (const kid of kids) {
    if (Array.isArray(kid)) out.push(...flat(kid));
    else if (kid !== null && kid !== undefined && kid !== false) out.push(kid as Node | string | number);
  }
  return out;
}

export function el<K extends keyof HTMLElementTagNameMap>(tag: K, props?: Props, ...kids: Kid[]): HTMLElementTagNameMap[K];
export function el(tag: string, props?: Props, ...kids: Kid[]): HTMLElement;
export function el(tag: string, props?: Props, ...kids: Kid[]): HTMLElement {
  const node = document.createElement(tag);
  for (const [key, value] of Object.entries(props ?? {})) {
    if (value === null || value === undefined || value === false) continue;
    if (key === "class") node.className = String(value);
    else if (key === "text") node.textContent = String(value);
    else if (key.startsWith("on")) node.addEventListener(key.slice(2), value as EventListener);
    else node.setAttribute(key, value === true ? "" : String(value));
  }
  node.append(...(flat(kids) as (Node | string)[]));
  return node;
}

export function svg(tag: string, attrs?: Props, ...kids: Kid[]): SVGElement {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [key, value] of Object.entries(attrs ?? {})) {
    if (key === "text") node.textContent = String(value);
    else if (value !== null && value !== undefined) node.setAttribute(key, String(value));
  }
  node.append(...(flat(kids) as (Node | string)[]));
  return node;
}
