"""jira unweblink <key> <url>"""

import argparse
from typing import final

from cli_kit import cli
from cli_kit.outcome import Done, NothingToDo

from jira_tools.commands.weblink import web_links_to

_DESCRIPTION = """\
Removes the issue's web links to the URL, every one there is. An issue without one is left
alone.

<key> is the issue's key, such as WEB-12, its number alone for one in the set space, or its URL.
"""


@final
class _Arguments(argparse.Namespace):
    """unweblink's arguments, which argparse always gives as they're required."""

    key: str
    url: str

    def __init__(self, *, key: str, url: str, **parsed: object) -> None:
        super().__init__(**parsed)
        self.key = key
        self.url = url


def register(subparsers: cli.Subparsers) -> None:
    parser = subparsers.add_command(
        "unweblink",
        "remove an issue's link to a web page",
        _DESCRIPTION,
        _Arguments,
        lambda args: unweblink(args.key, args.url),
    )
    _ = parser.add_argument("key", help="the issue's key, such as WEB-12")
    _ = parser.add_argument("url", help="the page's URL")


def unweblink(key: str, url: str) -> Done | NothingToDo:
    url = url.strip()
    jira, key, found = web_links_to(key, url)
    if not found:
        return NothingToDo(f"{key} has no link to {url}.")
    for link in found:
        jira.remove_web_link(key, link.get("id"))
    links = "link" if len(found) == 1 else f"{len(found)} links"
    return Done(f"Removed {key}'s {links} to {url}.", jira.issue_link(key).url)
