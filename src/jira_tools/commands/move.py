"""jira move <key> <status> [--resolution <name>] [--field <name>=<value>]...
[--field-file <name>=<path>]...
"""

import argparse
import sys
from typing import TextIO, final

from cli_kit import cli, outcome
from cli_kit.outcome import Done, NothingToDo, Precondition

from jira_tools import adf, api, config, keys, session
from jira_tools import fields as named
from jira_tools.json_values import at, mapping, text
from jira_tools.transitions import allowed, fields_needed, transition_to

_DESCRIPTION = """\
Moves the issue to status, such as "In Review", by the move its workflow has from its status
to that one. The status is matched ignoring case. An issue already there is left alone.

Some moves have a screen of fields to fill in, such as the resolution on a move to Done. When one
it needs isn't given, it stops before changing anything and says which, with the values each can
take. --resolution gives the resolution, matched ignoring case, and --field and --field-file any
other field on the move's screen, as jira edit takes them. The Markdown on stdin, if any, is
added as a comment as it moves.

<key> is the issue's key, such as WEB-12, its number alone for one in the set space, or its URL.
"""


@final
class _Arguments(argparse.Namespace):
    """move's arguments: the key, status and repeatable options, which argparse always gives,
    and the resolution."""

    key: str
    status: str
    fields: list[str]
    files: list[str]
    resolution: str | None = None

    def __init__(
        self, *, key: str, status: str, fields: list[str], files: list[str], **parsed: object
    ) -> None:
        super().__init__(**parsed)
        self.key = key
        self.status = status
        self.fields = fields
        self.files = files


def register(subparsers: cli.Subparsers) -> None:
    parser = subparsers.add_command(
        "move",
        "move an issue to a status, such as In Review",
        _DESCRIPTION,
        _Arguments,
        lambda args: move(
            args.key,
            args.status,
            resolution=args.resolution,
            fields=args.fields,
            files=args.files,
        ),
    )
    _ = parser.add_argument("key", help="the issue's key, such as WEB-12")
    _ = parser.add_argument("status", help="the status to move it to")
    _ = parser.add_argument("--resolution", help="the resolution to set, such as Done")
    _ = parser.add_argument(
        "--field",
        action="append",
        default=[],
        dest="fields",
        metavar="name=value",
        help="another field the move asks for; repeatable",
    )
    _ = parser.add_argument(
        "--field-file",
        action="append",
        default=[],
        dest="files",
        metavar="name=path",
        help="a field, its value read from a file; repeatable",
    )


def move(
    key: str,
    status: str,
    *,
    resolution: str | None = None,
    fields: list[str] | None = None,
    files: list[str] | None = None,
    stdin: TextIO | None = None,
) -> Done | NothingToDo:
    given_fields = named.given(fields or [], files or [], None)
    source = stdin or sys.stdin
    markdown = "" if source.isatty() else source.read().strip()
    settings = config.load()
    key = keys.issue_key(key, settings.space)
    jira = session.connect(settings)
    issue = mapping(session.fetch(jira, key).get("fields"))
    current = text(at(issue, "status", "name"))
    transition = transition_to(jira, key, current, status)
    if transition is None:
        return NothingToDo(f"{key} is already {current}.")

    screen = f"the move to {transition.status}"
    changes = named.convert(
        transition.fields, given_fields, jira, space=settings.space, screen=screen
    )
    sent = changes.json()
    if resolution is not None:
        if "resolution" in sent:
            name = text(transition.fields["resolution"].get("name", "Resolution"))
            raise Precondition(f"--resolution and --field both set {name}.", "Give it once.")
        sent["resolution"] = {"name": _resolution(key, transition, resolution)}
    comment = adf.from_markdown(markdown) if markdown else None
    given = set(sent) | ({"comment"} if comment else set[str]())
    if needs := fields_needed(key, transition, given, issue):
        raise needs

    # Jira takes a comment with a move only when the move's screen has it, so without one the
    # comment is added after moving.
    with_move = comment is not None and "comment" in transition.fields
    update = {"comment": [{"add": {"body": comment}}]} if with_move else None
    jira.transition(key, transition, sent, update)
    moved = f"Moved {key} to {transition.status}"
    if comment is None:
        return Done(f"{moved}.", jira.issue_link(key).url)
    if with_move:
        return Done(f"{moved}, with the comment.", jira.issue_link(key).url)
    outcome.changed(f"{moved}.")
    return Done(f"Commented on {key}.", jira.add_comment(key, comment))


def _resolution(key: str, transition: api.Transition, name: str) -> str:
    """The resolution the move allows that's name, ignoring case, as Jira names it. Raises
    Precondition when the move doesn't take a resolution, or not that one."""
    field = transition.fields.get("resolution")
    if field is None:
        raise Precondition(
            f"Moving {key} to {transition.status} can't set a resolution.",
            "Its workflow doesn't ask for one on that move.",
        )
    values = allowed(field)
    wanted = name.strip().casefold()
    if found := next((value for value in values if value.casefold() == wanted), None):
        return found
    raise Precondition(
        f"Moving {key} to {transition.status} can't resolve it as {name.strip()}.",
        f"It can be resolved as: {', '.join(values)}.",
    )
