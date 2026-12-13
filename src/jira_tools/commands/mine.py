"""jira mine [--space <key>]"""

import argparse
from typing import final

from cli_kit import cli
from cli_kit.outcome import NothingToDo

from jira_tools import config, session
from jira_tools.json_values import at, text

_DESCRIPTION = """\
Lists the open issues assigned to you in the set space, or the one given, grouped by status:
those in progress first, then those to do. Within each, the most recently updated come first.
"""

# The status categories open issues are in, in the order they're listed.
CATEGORIES = ["indeterminate", "new"]


@final
class _Arguments(argparse.Namespace):
    """mine's one option, the space."""

    space: str | None = None


def register(subparsers: cli.Subparsers) -> None:
    parser = subparsers.add_command(
        "mine",
        "list the open issues assigned to you",
        _DESCRIPTION,
        _Arguments,
        lambda args: mine(space=args.space),
    )
    _ = parser.add_argument("--space", help="the space's key, instead of the set one")


def mine(*, space: str | None = None) -> NothingToDo:
    settings = config.load()
    space = space or settings.space
    issues = session.connect(settings).open_assigned_to_me(space)
    if not issues:
        return NothingToDo(f"No open issues assigned to you in {space}.")

    groups: dict[str, list[dict[str, object]]] = {}
    for issue in issues:
        groups.setdefault(text(at(issue, "fields", "status", "name")), []).append(issue)

    def rank(status: str) -> int:
        category = text(at(groups[status][0], "fields", "status", "statusCategory", "key"))
        return CATEGORIES.index(category) if category in CATEGORIES else len(CATEGORIES)

    key_width = max(len(text(issue.get("key"))) for issue in issues)
    type_width = max(len(text(at(issue, "fields", "issuetype", "name"))) for issue in issues)
    for status in sorted(groups, key=rank):
        print(status)
        for issue in groups[status]:
            key = text(issue.get("key"))
            kind = text(at(issue, "fields", "issuetype", "name"))
            summary = text(at(issue, "fields", "summary"))
            print(f"  {key:<{key_width}}  {kind:<{type_width}}  {summary}")
    count = f"{len(issues)} open issue{'' if len(issues) == 1 else 's'}"
    return NothingToDo(f"{count} assigned to you in {space}.")
