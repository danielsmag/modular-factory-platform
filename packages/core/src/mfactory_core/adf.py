"""Atlassian Document Format, the JSON that Jira keeps rich text in, as Markdown-like text.

It is for an agent to read, so it keeps the words, lists, code and links and drops the looks. A node this module does
not know gives the text inside it. The document was written by anyone who can open a ticket: a malformed one gives
less text, never an error.
"""

from collections.abc import Callable
from typing import Any, Final

MAX_DEPTH: Final = 40
"""Nodes nested deeper than this are left out: nobody writes them, and each level is a call."""


def to_text(document: object) -> str:
    """The document's text. Empty for None, which is how Jira gives an empty description."""
    return _blocks(_children(document), 0).strip()


def _children(node: object) -> list[dict[str, Any]]:
    content: object = node.get("content") if isinstance(node, dict) else None
    return [child for child in content if isinstance(child, dict)] if isinstance(content, list) else []


def _attr(node: dict[str, Any], *names: str) -> str:
    """The first of the node's attributes that has a value."""
    attrs: object = node.get("attrs")
    found: list[object] = [attrs.get(name) for name in names] if isinstance(attrs, dict) else []
    return next((str(value) for value in found if value not in (None, "")), "")


def _blocks(nodes: list[dict[str, Any]], depth: int, between: str = "\n\n") -> str:
    parts: list[str] = [_block(node, depth) for node in nodes] if depth < MAX_DEPTH else []
    return between.join(part for part in parts if part.strip())


def _block(node: dict[str, Any], depth: int) -> str:
    kind: object = node.get("type")
    children: list[dict[str, Any]] = _children(node)
    match kind:
        case "paragraph":
            return _inline(children)
        case "heading":
            level: str = _attr(node, "level")
            return f"{'#' * (int(level) if level in '123456' and level else 1)} {_inline(children)}"
        case "codeBlock":
            return f"```{_attr(node, 'language')}\n{_inline(children)}\n```"
        case "bulletList":
            return _list(children, depth, lambda at: "- ")
        case "orderedList":
            return _list(children, depth, lambda at: f"{at + 1}. ")
        case "taskList":
            return _list(children, depth, lambda at: "- [x] " if _attr(children[at], "state") == "DONE" else "- [ ] ")
        case "blockquote":
            return "\n".join(f"> {line}".rstrip() for line in _blocks(children, depth + 1).splitlines())
        case "rule":
            return "---"
        case "table":
            return _blocks(children, depth + 1, "\n")
        case "tableRow":
            cells: list[str] = [" ".join(_blocks(_children(cell), depth + 2).split()) for cell in children]
            return f"| {' | '.join(cells)} |"
        case "mediaSingle" | "mediaGroup" | "media":
            return "[attachment]"
        case "blockCard" | "embedCard":
            return _attr(node, "url")
    if any(child.get("type") == "text" for child in children):  # a node that holds words, such as a task
        return _inline(children)
    return _blocks(children, depth + 1)


def _list(items: list[dict[str, Any]], depth: int, mark: Callable[[int], str]) -> str:
    lines: list[str] = []
    for at, item in enumerate(items):
        start: str = mark(at)
        first, *rest = _block({"content": _children(item)}, depth + 1).splitlines() or [""]
        lines += [start + first, *(f"{' ' * len(start)}{line}".rstrip() for line in rest)]
    return "\n".join(lines)


def _inline(nodes: list[dict[str, Any]]) -> str:
    out: list[str] = []
    for node in nodes:
        match node.get("type"):
            case "text":
                out.append(_linked(node))
            case "hardBreak":
                out.append("\n")
            case "inlineCard":
                out.append(_attr(node, "url"))
            case _:  # a mention, an emoji, a status, a date
                out.append(_attr(node, "text", "shortName", "timestamp"))
    return "".join(out)


def _linked(node: dict[str, Any]) -> str:
    text: str = str(node.get("text") or "")
    marks: object = node.get("marks")
    for mark in marks if isinstance(marks, list) else []:
        if isinstance(mark, dict) and mark.get("type") == "link":
            href: str = _attr(mark, "href")
            return f"[{text}]({href})" if href and href != text else text
    return text
