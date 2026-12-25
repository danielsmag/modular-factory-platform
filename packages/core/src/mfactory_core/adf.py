"""Atlassian Document Format, the JSON that Jira keeps rich text in, from and to Markdown.

``to_text`` is for an agent to read, so it keeps the words, lists, code and links and drops the looks. A node it does
not know gives the text inside it. The document was written by anyone who can open a ticket: a malformed one gives
less text, never an error.

``from_markdown`` is for the platform's comments. It knows what agents write: headings, paragraphs, lists, code, quotes,
rules, tables (kept as they are, in a code block), bold and links to web addresses. Anything else stays the text it is.
It loads no image and makes no mention from the text, so the text cannot make a comment notify someone: only the
accounts the caller names are mentioned.
"""

import re
from collections.abc import Callable, Sequence
from typing import Any, Final

MAX_DEPTH: Final = 40
"""Nodes nested deeper than this are left out: nobody writes them, and each level is a call."""
_FENCE: Final = re.compile(r" {0,3}(`{3,}|~{3,})\s*([\w+#.-]*)[^`]*$")
_HEADING: Final = re.compile(r" {0,3}(#{1,6})\s+(.*?)\s*#*$")
_RULE: Final = re.compile(r" {0,3}([-*_])(?:\s*\1){2,}\s*$")
_ITEM: Final = re.compile(r"(\s*)([-*+]|\d{1,9}[.)])(?:\s+(.*))?$")
_QUOTE: Final = re.compile(r" {0,3}> ?(.*)$")
_INLINE: Final = re.compile(
    r"(?P<ticks>`+)(?P<code>.+?)(?<!`)(?P=ticks)(?!`)"
    r"|\*\*(?P<bold>\S(?:.*?\S)?)\*\*"
    r"|\[(?P<text>[^\[\]]+)\]\((?P<href>https?://[^\s()]+)\)"
    r"|(?P<url>https?://[^\s<>()\[\]`*\"']*[^\s<>()\[\]`*\"'.,;:!?])"
)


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


def from_markdown(text: str, mentions: Sequence[str] = ()) -> dict[str, Any]:
    """The document a comment is sent as.

    ``mentions`` are Jira account ids to notify, in a paragraph before the last block: the comment's marker stays last.
    """
    content: list[dict[str, Any]] = _parse(text.splitlines(), 0)
    if mentions:
        told: list[dict[str, Any]] = []
        for account in mentions:
            told += [{"type": "text", "text": " "}] if told else []
            told.append({"type": "mention", "attrs": {"id": account}})
        content.insert(max(len(content) - 1, 0), {"type": "paragraph", "content": told})
    return {"version": 1, "type": "doc", "content": content}


def _parse(lines: list[str], depth: int) -> list[dict[str, Any]]:
    """The blocks of ``lines``. Inside a list or a quote (``depth`` > 0) Jira takes no heading, rule or quote: a heading
    is a bold paragraph there, and the others give what is in them."""
    out: list[dict[str, Any]] = []
    if depth >= MAX_DEPTH:
        return [_paragraph(lines)]
    at: int = 0
    while at < len(lines):
        line: str = lines[at]
        start: int = at
        if not line.strip():
            at += 1
        elif fence := _FENCE.match(line):
            at += 1
            while at < len(lines) and not _closes(lines[at], fence[1]):
                at += 1
            out.append(_code(lines[start + 1 : at], fence[2]))
            at += 1
        elif heading := _HEADING.match(line):
            words: list[dict[str, Any]] = _spans(heading[2], [{"type": "strong"}] if depth else [])
            out.append(
                {"type": "paragraph", "content": words}
                if depth
                else {"type": "heading", "attrs": {"level": len(heading[1])}, "content": words}
            )
            at += 1
        elif _RULE.match(line):
            out += [] if depth else [{"type": "rule"}]
            at += 1
        elif _QUOTE.match(line):
            quoted: list[str] = []
            while at < len(lines) and (quote := _QUOTE.match(lines[at])):
                quoted.append(quote[1])
                at += 1
            inside: list[dict[str, Any]] = _parse(quoted, depth + 1)
            out += inside if depth or not inside else [{"type": "blockquote", "content": inside}]
        elif line.lstrip().startswith("|"):
            while at < len(lines) and lines[at].lstrip().startswith("|"):
                at += 1
            out.append(_code(lines[start:at], ""))
        elif _ITEM.match(line):
            found, at = _items(lines, at, depth)
            out.append(found)
        else:
            at += 1
            while at < len(lines) and lines[at].strip() and not _starts_block(lines[at]):
                at += 1
            out.append(_paragraph(lines[start:at]))
    return out


def _starts_block(line: str) -> bool:
    return line.lstrip().startswith("|") or any(p.match(line) for p in (_FENCE, _HEADING, _RULE, _QUOTE, _ITEM))


def _closes(line: str, fence: str) -> bool:
    mark: str = line.strip()
    return len(mark) >= len(fence) and set(mark) == {fence[0]}


def _items(lines: list[str], at: int, depth: int) -> tuple[dict[str, Any], int]:
    """The list that starts at ``lines[at]``, and where it ends. What is indented under an item belongs to it."""
    first: re.Match[str] | None = _ITEM.match(lines[at])
    assert first is not None
    indent, ordered = len(first[1]), first[2][0].isdigit()
    items: list[dict[str, Any]] = []
    while at < len(lines):
        item: re.Match[str] | None = _ITEM.match(lines[at])
        if item is None or len(item[1]) != indent or item[2][0].isdigit() != ordered or _RULE.match(lines[at]):
            break
        body: list[str] = [item[3] or ""]
        at += 1
        while at < len(lines):
            line: str = lines[at]
            deeper: bool = len(line) - len(line.lstrip()) > indent
            if not line.strip():
                follows: str = next((later for later in lines[at:] if later.strip()), "")
                if len(follows) - len(follows.lstrip()) <= indent:
                    break
            elif not deeper and _starts_block(line):
                break
            width: int = indent + len(item[2]) + 1
            body.append(line[width:] if not line[:width].strip() else line.lstrip())
            at += 1
        inside: list[dict[str, Any]] = _parse(body, depth + 1)
        if not inside or inside[0]["type"] not in ("paragraph", "codeBlock"):  # an item cannot start with a list
            inside.insert(0, {"type": "paragraph", "content": []})
        items.append({"type": "listItem", "content": inside})
        ahead: int = at
        while ahead < len(lines) and not lines[ahead].strip():
            ahead += 1
        if ahead < len(lines) and _ITEM.match(lines[ahead]):  # a blank line between two items
            at = ahead
    if not ordered:
        return {"type": "bulletList", "content": items}, at
    return {"type": "orderedList", "attrs": {"order": int(first[2][:-1])}, "content": items}, at


def _code(lines: list[str], language: str) -> dict[str, Any]:
    text: str = "\n".join(lines)
    node: dict[str, Any] = {"type": "codeBlock", "content": [{"type": "text", "text": text}] if text else []}
    return node | {"attrs": {"language": language}} if language else node


def _paragraph(lines: list[str]) -> dict[str, Any]:
    content: list[dict[str, Any]] = []
    for line in lines:
        content += [{"type": "hardBreak"}] if content else []
        content += _spans(line.strip(), [])
    return {"type": "paragraph", "content": content}


def _spans(text: str, marks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The pieces of one line, each with ``marks`` and its own."""
    out: list[dict[str, Any]] = []

    def add(piece: str, *more: dict[str, Any]) -> None:
        if piece:
            every: list[dict[str, Any]] = [*marks, *more]
            out.append({"type": "text", "text": piece} | ({"marks": every} if every else {}))

    end: int = 0
    for found in _INLINE.finditer(text):
        add(text[end : found.start()])
        end = found.end()
        if found["code"] is not None:  # Jira allows no other mark on code
            out.append({"type": "text", "text": found["code"], "marks": [{"type": "code"}]})
        elif found["bold"] is not None:
            out += _spans(found["bold"], marks if {"type": "strong"} in marks else [*marks, {"type": "strong"}])
        else:
            href: str = found["href"] or found["url"]
            add(found["text"] or href, {"type": "link", "attrs": {"href": href}})
    add(text[end:])
    return out
