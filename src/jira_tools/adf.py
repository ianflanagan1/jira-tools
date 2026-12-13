"""Markdown turned into the Atlassian Document Format (ADF), which Jira Cloud's API takes for an
issue's description and comments, and ADF read back as Markdown (see to_markdown).

It covers what an issue's description needs: paragraphs, headings, bullet and numbered lists,
fenced code blocks, and inline code, bold and links. Lists are flat: an indented line continues
the item above it. Anything else is kept as text.
"""

import re
from collections.abc import Callable, Mapping
from datetime import UTC, datetime

from jira_tools.json_values import mapping, mappings, number
from jira_tools.json_values import text as string

HEADING = re.compile(r"^(#{1,6})\s+(.*)$")
FENCE = re.compile(r"^(`{3,})\s*([^`\s]*)\s*$")
BULLET = re.compile(r"^[-*+]\s+(.*)$")
NUMBERED = re.compile(r"^\d+[.)]\s+(.*)$")
INLINE = re.compile(r"`([^`]+)`|\*\*(.+?)\*\*|\[([^\]]+)\]\(([^)\s]+)\)")
_DEEPEST_HEADING = 6


def from_markdown(markdown: str) -> dict[str, object]:
    """The ADF document for markdown."""
    return {"type": "doc", "version": 1, "content": _blocks(markdown.splitlines())}


def _blocks(lines: list[str]) -> list[dict[str, object]]:
    blocks: list[dict[str, object]] = []
    paragraph: list[str] = []
    i = 0

    def end_paragraph() -> None:
        if paragraph:
            blocks.append({"type": "paragraph", "content": _inline(" ".join(paragraph))})
            paragraph.clear()

    while i < len(lines):
        line = lines[i]
        stripped = line.strip()
        if fence := FENCE.match(stripped):
            end_paragraph()
            end = next(
                (j for j in range(i + 1, len(lines)) if _closes(lines[j].strip(), fence[1])), None
            )
            body = lines[i + 1 : end]
            blocks.append(_code_block(fence[2], "\n".join(body)))
            i = len(lines) if end is None else end + 1
        elif not stripped:
            end_paragraph()
            i += 1
        elif heading := HEADING.match(stripped):
            end_paragraph()
            level = len(heading[1])
            blocks.append(
                {"type": "heading", "attrs": {"level": level}, "content": _inline(heading[2])}
            )
            i += 1
        elif BULLET.match(stripped) or NUMBERED.match(stripped):
            end_paragraph()
            kind = BULLET if BULLET.match(stripped) else NUMBERED
            items, i = _list_items(lines, i, kind)
            list_type = "bulletList" if kind is BULLET else "orderedList"
            blocks.append({"type": list_type, "content": items})
        else:
            paragraph.append(stripped)
            i += 1
    end_paragraph()
    return blocks


def _list_items(
    lines: list[str], i: int, kind: re.Pattern[str]
) -> tuple[list[dict[str, object]], int]:
    """The items of the list starting at line i whose markers match kind, and the line after it.
    An indented line that isn't an item continues the one above."""
    texts: list[str] = []
    while i < len(lines):
        line = lines[i]
        if item := kind.match(line.strip()):
            texts.append(item[1].strip())
        elif texts and line[:1].isspace() and line.strip():
            texts[-1] += " " + line.strip()
        else:
            break
        i += 1
    items: list[dict[str, object]] = [
        {"type": "listItem", "content": [{"type": "paragraph", "content": _inline(text)}]}
        for text in texts
    ]
    return items, i


def _closes(line: str, opening: str) -> bool:
    """Whether line closes the fence opened by opening: backticks alone, at least as many."""
    return len(line) >= len(opening) and set(line) == {"`"}


def _code_block(language: str, body: str) -> dict[str, object]:
    block: dict[str, object] = {"type": "codeBlock"}
    if language:
        block["attrs"] = {"language": language}
    if body:
        block["content"] = [{"type": "text", "text": body}]
    return block


def _inline(text: str) -> list[dict[str, object]]:
    """Text nodes for text, marked where it has inline code, bold or a link."""
    nodes: list[dict[str, object]] = []
    position = 0
    for match in INLINE.finditer(text):
        if match.start() > position:
            nodes.append(_text(text[position : match.start()]))
        code, bold, label, href = match.groups()
        if code is not None:
            nodes.append(_text(code, {"type": "code"}))
        elif bold is not None:
            nodes.append(_text(bold, {"type": "strong"}))
        else:
            nodes.append(_text(label, {"type": "link", "attrs": {"href": href}}))
        position = match.end()
    if position < len(text):
        nodes.append(_text(text[position:]))
    return nodes


def _text(value: str, *marks: dict[str, object]) -> dict[str, object]:
    node: dict[str, object] = {"type": "text", "text": value}
    if marks:
        node["marks"] = list(marks)
    return node


def to_markdown(doc: Mapping[str, object], heading_offset: int = 0) -> str:
    """Markdown for an ADF document, such as an issue's description or a comment.

    It covers what Jira's editor makes: what from_markdown writes, and nested and task lists,
    quotes, panels, tables, expands, rules, mentions, emoji, dates, statuses and links to pages.
    An embedded file is named, as [attachment: <name>]. A node it doesn't know keeps its text.
    heading_offset moves every heading down that many levels, to sit under a section.
    """
    return _md_blocks(mappings(doc.get("content", [])), heading_offset, "\n\n")


def _md_blocks(nodes: list[dict[str, object]], offset: int, between: str) -> str:
    return between.join(text for node in nodes if (text := _md_block(node, offset)))


def _md_block(node: Mapping[str, object], offset: int) -> str:
    content = mappings(node.get("content", []))
    attrs = mapping(node.get("attrs", {}))
    match node.get("type"):
        case "paragraph":
            return _md_inline(content)
        case "heading":
            level = min(_DEEPEST_HEADING, _whole(attrs.get("level", 1)) + offset)
            return "#" * level + " " + _md_inline(content)
        case "bulletList":
            return _md_list(content, lambda _: "- ", offset)
        case "orderedList":
            start = _whole(attrs.get("order", 1))
            return _md_list(content, lambda n: f"{start + n}. ", offset)
        case "taskList" | "decisionList":
            return _md_list(content, lambda _: "- ", offset)
        case "codeBlock":
            body = "".join(string(child.get("text", "")) for child in content)
            fence = "`" * max(
                [3, *(run.end() - run.start() + 1 for run in re.finditer("`+", body))]
            )
            return f"{fence}{string(attrs.get('language', ''))}\n{body}\n{fence}"
        case "blockquote":
            return _quoted(_md_blocks(content, offset, "\n\n"))
        case "panel":
            label = f"**{string(attrs.get('panelType', 'info')).capitalize()}:** "
            return _quoted(label + _md_blocks(content, offset, "\n\n"))
        case "rule":
            return "---"
        case "table":
            return _md_table(content, offset)
        case "expand" | "nestedExpand":
            body = _md_blocks(content, offset, "\n\n")
            title = f"**{string(attrs.get('title', ''))}**"
            return "\n\n".join(part for part in (title, body) if part)
        case "mediaSingle" | "mediaGroup":
            return " ".join(_md_inline_node(child) for child in content)
        case "blockCard" | "embedCard":
            return f"<{string(attrs.get('url', ''))}>"
        case _ if any(child.get("type") != "text" and "content" in child for child in content):
            return _md_blocks(content, offset, "\n\n")
        case _:
            return _md_inline(content)


def _md_list(items: list[dict[str, object]], marker: Callable[[int], str], offset: int) -> str:
    """Each item on its own line after its marker, a following line indented to sit under it."""
    lines: list[str] = []
    for n, item in enumerate(items):
        prefix = marker(n)
        if item.get("type") in ("taskItem", "decisionItem"):
            done = mapping(item.get("attrs", {})).get("state") in ("DONE", "DECIDED")
            prefix += "[x] " if done else "[ ] "
            body = _md_inline(mappings(item.get("content", [])))
        else:
            body = _md_blocks(mappings(item.get("content", [])), offset, "\n")
        first, *rest = body.split("\n")
        lines.append(prefix + first)
        lines += [" " * len(marker(n)) + line if line else "" for line in rest]
    return "\n".join(lines)


def _md_table(rows: list[dict[str, object]], offset: int) -> str:
    """A Markdown table, its first row the header."""
    cells = [
        [
            _md_blocks(mappings(cell.get("content", [])), offset, " ")
            .replace("\n", " ")
            .replace("|", "\\|")
            for cell in mappings(row.get("content", []))
        ]
        for row in rows
    ]
    if not cells:
        return ""
    width = max(len(row) for row in cells)
    lines = ["| " + " | ".join(row + [""] * (width - len(row))) + " |" for row in cells]
    lines.insert(1, "| " + " | ".join(["---"] * width) + " |")
    return "\n".join(lines)


def _quoted(text: str) -> str:
    return "\n".join(f"> {line}" if line else ">" for line in text.split("\n"))


def _md_inline(nodes: list[dict[str, object]]) -> str:
    return "".join(_md_inline_node(node) for node in nodes)


def _md_inline_node(node: Mapping[str, object]) -> str:
    attrs = mapping(node.get("attrs", {}))
    match node.get("type"):
        case "text":
            return _marked(string(node.get("text", "")), mappings(node.get("marks", [])))
        case "hardBreak":
            return "\n"
        case "mention":
            name = string(attrs.get("text", ""))
            return name if name.startswith("@") else f"@{name}"
        case "emoji":
            return string(attrs.get("text")) or string(attrs.get("shortName", ""))
        case "inlineCard":
            return f"<{string(attrs.get('url', ''))}>"
        case "status":
            return f"[{string(attrs.get('text', ''))}]"
        case "date":
            moment = datetime.fromtimestamp(_timestamp(attrs.get("timestamp", 0)) / 1000, UTC)
            return moment.date().isoformat()
        case "media" | "mediaInline":
            return f"[attachment: {string(attrs.get('alt')) or string(attrs.get('id')) or 'file'}]"
        case _:
            return _md_inline(mappings(node.get("content", []))) or string(attrs.get("text", ""))


def _marked(text: str, marks: list[dict[str, object]]) -> str:
    """text with its marks: code innermost, then bold, italic and strike, a link outermost."""
    kinds = {mark.get("type"): mark for mark in marks}
    if "code" in kinds:
        text = f"`{text}`"
    if "strong" in kinds:
        text = f"**{text}**"
    if "em" in kinds:
        text = f"*{text}*"
    if "strike" in kinds:
        text = f"~~{text}~~"
    if link := kinds.get("link"):
        text = f"[{text}]({string(mapping(link.get('attrs', {})).get('href', ''))})"
    return text


def _whole(value: object) -> int:
    """A whole number ADF gives, such as a heading's level, or 0 when it isn't a number."""
    found = number(value)
    return 0 if found is None else int(found)


def _timestamp(value: object) -> int:
    """A date's time, in milliseconds since 1970, which ADF gives as a string."""
    if isinstance(value, str):
        return int(value)
    return _whole(value)
