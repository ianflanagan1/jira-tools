"""jira view <key>"""

import argparse
from collections.abc import Mapping, Sequence
from typing import final

from cli_kit import cli
from cli_kit.outcome import NothingToDo

from jira_tools import adf, config, keys, session
from jira_tools.json_values import (
    as_listed,
    as_mapping,
    at,
    listed,
    mapping,
    mappings,
    number,
    text,
)

_DESCRIPTION = """\
Prints the issue as Markdown: its summary, type, status, resolution, people, labels, dates and
time; its description and any other rich-text fields, such as acceptance criteria; any other
custom field that's set, such as story points; its parent, subtasks and linked issues; its web
links; its attachments; and its comments, oldest first, each with its id. It's all someone needs
to work on the issue, so it's also what to give Claude to work on it.

<key> is the issue's key, such as WEB-12, its number alone for one in the set space, or its URL.
"""

# The kinds of custom field shown under Other fields, as their schemas name them: those whose
# values read as a word or two. The rest, such as an issue's rank, are Jira's own workings.
SIMPLE = {"string", "number", "date", "datetime", "option", "user", "version", "component"}
SPRINT = "com.pyxis.greenhopper.jira:gh-sprint"
_KILOBYTE = 1024


@final
class _Arguments(argparse.Namespace):
    """view's one argument, the key, which argparse always gives as it's required."""

    key: str

    def __init__(self, *, key: str, **parsed: object) -> None:
        super().__init__(**parsed)
        self.key = key


def register(subparsers: cli.Subparsers) -> None:
    parser = subparsers.add_command(
        "view",
        "show an issue as Markdown, with its comments",
        _DESCRIPTION,
        _Arguments,
        lambda args: view(args.key),
    )
    _ = parser.add_argument("key", help="the issue's key, such as WEB-12")


def view(key: str) -> NothingToDo:
    settings = config.load()
    key = keys.issue_key(key, settings.space)
    jira = session.connect(settings)
    issue = session.fetch(jira, key)
    comments = jira.comments(key) or []
    web_links = jira.web_links(key)
    print(markdown(issue, comments, jira.issue_link(key).url, web_links))
    return NothingToDo(f"{key} is {text(at(issue, 'fields', 'status', 'name'))}.")


def markdown(
    issue: Mapping[str, object],
    comments: Sequence[Mapping[str, object]],
    url: str,
    web_links: Sequence[Mapping[str, object]] | None = None,
) -> str:
    """The issue, with its comments and web links, as a Markdown document."""
    fields = mapping(issue.get("fields"))
    names = {field: text(name) for field, name in mapping(issue.get("names", {})).items()}
    sections = [
        f"# {text(issue.get('key'))}: {text(fields.get('summary', ''))}",
        _facts(fields, url),
    ]

    description = adf.to_markdown(mapping(fields.get("description")), heading_offset=2)
    sections.append(f"## Description\n\n{description or 'None.'}")
    for field, value in fields.items():
        if (
            field != "description"
            and _is_document(value)
            and (found := adf.to_markdown(mapping(value), heading_offset=2))
        ):
            sections.append(f"## {names.get(field, field)}\n\n{found}")
    schemas = mapping(issue.get("schema", {}))
    others = [
        f"- {names.get(field, field)}: {plain}"
        for field, value in fields.items()
        if field.startswith("customfield_")
        and _is_simple(mapping(schemas.get(field, {})))
        and not _is_document(value)
        and (plain := _plain(value))
    ]
    if others:
        sections.append("## Other fields\n\n" + "\n".join(others))

    subtasks = [f"- {_summary(task)}" for task in mappings(fields.get("subtasks"))]
    links = [
        f"- {text(at(link, 'type', 'outward'))} {_summary(mapping(link['outwardIssue']))}"
        if "outwardIssue" in link
        else f"- {text(at(link, 'type', 'inward'))} {_summary(mapping(link.get('inwardIssue')))}"
        for link in mappings(fields.get("issuelinks"))
    ]
    web = [
        f"- [{text(at(link, 'object', 'title'))}]({text(at(link, 'object', 'url'))})"
        for link in web_links or []
    ]
    files = [
        f"- [{text(file.get('filename'))}]({text(file.get('content'))})"
        + f" ({text(file.get('mimeType'))}, {_size(number(file.get('size')) or 0)})"
        for file in mappings(fields.get("attachment"))
    ]
    for heading, lines in (
        ("Subtasks", subtasks),
        ("Linked issues", links),
        ("Web links", web),
        ("Attachments", files),
    ):
        if lines:
            sections.append(f"## {heading}\n\n" + "\n".join(lines))

    if comments:
        sections.append("## Comments")
        for comment in comments:
            author = text(mapping(comment.get("author", {})).get("displayName", "Someone"))
            body = adf.to_markdown(mapping(comment.get("body")), heading_offset=3)
            created = text(comment.get("created", ""))[:10]
            heading = f"{author}, {created} (comment {comment.get('id')})"
            sections.append(f"### {heading}\n\n{body}")
    return "\n\n".join(sections)


def _facts(fields: Mapping[str, object], url: str) -> str:
    def name(value: object) -> str:
        found = mapping(value)
        return text(found.get("name")) or text(found.get("displayName"))

    def names(values: object) -> str:
        return ", ".join(
            value if isinstance(value, str) else name(value) for value in listed(values)
        )

    facts = [
        ("Type", name(fields.get("issuetype"))),
        ("Status", name(fields.get("status"))),
        ("Resolution", name(fields.get("resolution"))),
        ("Priority", name(fields.get("priority"))),
        ("Assignee", name(fields.get("assignee")) or "Unassigned"),
        ("Reporter", name(fields.get("reporter"))),
        ("Labels", names(fields.get("labels"))),
        ("Components", names(fields.get("components"))),
        ("Fix versions", names(fields.get("fixVersions"))),
        ("Affects versions", names(fields.get("versions"))),
        ("Parent", _summary(mapping(fields["parent"])) if fields.get("parent") else ""),
        ("Due", text(fields.get("duedate"))),
        *_tracked(fields),
        ("Created", text(fields.get("created"))[:10]),
        ("Updated", text(fields.get("updated"))[:10]),
        ("URL", url),
    ]
    return "\n".join(f"- {label}: {value}" for label, value in facts if value)


def _tracked(fields: Mapping[str, object]) -> list[tuple[str, str]]:
    """The time estimated, spent and remaining on the issue, as Jira writes it, and how many
    people watch it."""
    time = mapping(fields.get("timetracking"))
    watchers = at(fields, "watches", "watchCount")
    return [
        ("Original estimate", text(time.get("originalEstimate"))),
        ("Time spent", text(time.get("timeSpent"))),
        ("Remaining", text(time.get("remainingEstimate"))),
        ("Watchers", str(watchers or "")),
    ]


def _summary(issue: Mapping[str, object]) -> str:
    """Another issue in one line: its key, status and summary."""
    fields = mapping(issue.get("fields", {}))
    status = text(mapping(fields.get("status", {})).get("name", ""))
    return f"{text(issue.get('key'))} ({status}): {text(fields.get('summary', ''))}"


def _is_simple(schema: Mapping[str, object]) -> bool:
    if schema.get("type") == "array":
        return schema.get("items") in SIMPLE or schema.get("custom") == SPRINT
    return schema.get("type") in SIMPLE


def _plain(value: object) -> str:
    """A simple field's value as text: an option, version, sprint or person by its name, a list
    of them joined, and a whole number without its decimal point."""
    if (values := as_listed(value)) is not None:
        return ", ".join(found for item in values if (found := _plain(item)))
    if (fields := as_mapping(value)) is not None:
        return str(fields.get("value") or fields.get("name") or fields.get("displayName") or "")
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return "" if value is None else str(value)


def _is_document(value: object) -> bool:
    return mapping(value).get("type") == "doc"


def _size(size: float) -> str:
    if size < _KILOBYTE:
        return f"{size} bytes"
    if size < _KILOBYTE * _KILOBYTE:
        return f"{size / _KILOBYTE:.0f} KB"
    return f"{size / _KILOBYTE / _KILOBYTE:.1f} MB"
