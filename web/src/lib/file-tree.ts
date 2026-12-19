// A file tree from the root of the paths it is given: folders first, then files, each sorted by name.
// Nested lists draw the connectors. Folders remember whether they are open.
import { el } from "./dom";

export type TreeFile = {
  path: string;
  href?: string;
  current?: boolean;
  title?: string;
  bad?: boolean;
  focus?: string;
  onclick?: () => void;
};

type Folder = { name: string; path: string; folders: Map<string, Folder>; files: TreeFile[] };

const folded = new Set<string>();

function treeOf(files: TreeFile[]): Folder {
  const root: Folder = { name: "", path: "", folders: new Map(), files: [] };
  for (const file of files) {
    const parts = file.path.split("/").filter((p) => p.length);
    let at = root;
    parts.slice(0, -1).forEach((part, i) => {
      let next = at.folders.get(part);
      if (!next) {
        next = { name: part, path: parts.slice(0, i + 1).join("/"), folders: new Map(), files: [] };
        at.folders.set(part, next);
      }
      at = next;
    });
    at.files.push({ ...file, path: parts.join("/") || file.path });
  }
  return root;
}

function byName(a: { name: string }, b: { name: string }): number {
  return a.name.localeCompare(b.name, undefined, { sensitivity: "base", numeric: true });
}

function fileName(path: string): string {
  return path.split("/").pop() ?? path;
}

function fileRow(file: TreeFile): HTMLElement {
  const name = fileName(file.path);
  const cls = "ftree-row ftree-file" + (file.bad ? " bad" : "");
  const kids = [el("span", { class: "mono", text: name })];
  if (file.href) {
    return el("a", {
      class: cls, href: file.href, title: file.title ?? file.path,
      "aria-current": file.current ? "page" : null, "data-focus": file.focus ?? `ftree:${file.path}`,
    }, kids);
  }
  return el("button", {
    type: "button", class: cls, title: file.title ?? file.path,
    "aria-current": file.current ? "page" : null, "aria-pressed": file.current ? "true" : "false",
    "data-focus": file.focus ?? `ftree:${file.path}`, onclick: file.onclick,
  }, kids);
}

function folderNode(folder: Folder, foldKey: string): HTMLElement {
  const key = `${foldKey}:${folder.path}`;
  const details = el("details", { class: "ftree-folder", open: !folded.has(key) },
    el("summary", { class: "ftree-row ftree-dir", "data-focus": `ftree:${key}` },
      el("span", { class: "ftree-caret", "aria-hidden": "true" }),
      el("span", { class: "mono", text: `${folder.name}/` })),
    branch(folder, foldKey));
  details.addEventListener("toggle", () => {
    if (details.open) folded.delete(key);
    else folded.add(key);
  });
  return details;
}

function branch(folder: Folder, foldKey: string): HTMLElement {
  const folders = [...folder.folders.values()].sort(byName);
  const files = [...folder.files].sort((a, b) => fileName(a.path).localeCompare(fileName(b.path), undefined, { sensitivity: "base", numeric: true }));
  return el("ul", { class: "ftree-kids" },
    folders.map((child) => el("li", {}, folderNode(child, foldKey))),
    files.map((file) => el("li", {}, fileRow(file))));
}

/** The tree of `files`, starting at the root of their paths. */
export function fileTree(files: TreeFile[], foldKey: string): HTMLElement {
  const root = treeOf(files);
  return el("div", { class: "ftree" }, branch(root, foldKey));
}
