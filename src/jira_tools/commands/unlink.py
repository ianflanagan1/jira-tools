"""jira unlink <key> <relation> <other>"""

import argparse
from typing import final

from cli_kit import cli
from cli_kit.outcome import Done, NothingToDo

from jira_tools.commands.link import existing, linking, relation_named
from jira_tools.json_values import text

_DESCRIPTION = """\
Removes the link that reads, from the issue, relation the other one, such as "is blocked by",
from both issues. It's matched as jira link matches it. Issues not linked so are left alone.

<key> and <other> are each an issue's key, such as WEB-12, its number alone for one in the set
space, or its URL.
"""


@final
class _Arguments(argparse.Namespace):
    """unlink's arguments, which argparse always gives as they're required."""

    key: str
    relation: str
    other: str

    def __init__(self, *, key: str, relation: str, other: str, **parsed: object) -> None:
        super().__init__(**parsed)
        self.key = key
        self.relation = relation
        self.other = other


def register(subparsers: cli.Subparsers) -> None:
    parser = subparsers.add_command(
        "unlink",
        'remove a link between two issues, such as "is blocked by"',
        _DESCRIPTION,
        _Arguments,
        lambda args: unlink(args.key, args.relation, args.other),
    )
    _ = parser.add_argument("key", help="the issue's key, such as WEB-12")
    _ = parser.add_argument("relation", help='how it relates to the other, such as "is blocked by"')
    _ = parser.add_argument("other", help="the other issue's key")


def unlink(key: str, relation: str, other: str) -> Done | NothingToDo:
    jira, key, other, fields = linking(key, other)
    found = relation_named(jira, relation)
    stated = f"{key} {found.reads} {other}"
    link = existing(fields, found, other)
    if link is None:
        return NothingToDo(f"Not linked: {stated}.")
    jira.unlink(text(link.get("id")))
    return Done(f"Unlinked: {stated}.", jira.issue_link(key).url)
