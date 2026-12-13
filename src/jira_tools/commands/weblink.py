"""jira weblink <key> <url> [<title>]"""

import argparse
import urllib.parse
from typing import final

from cli_kit import cli
from cli_kit.outcome import Done, NothingToDo, Precondition

from jira_tools import api, config, keys, session
from jira_tools.json_values import at

_DESCRIPTION = """\
Links the issue to a web page, such as a pull request or a document, titled <title>, or by its
URL when there's none. Jira calls these remote links, and lists them apart from linked issues.
A URL the issue already links to keeps that link: with the same title it's left alone, and with
another it's retitled.

<key> is the issue's key, such as WEB-12, its number alone for one in the set space, or its URL.
"""


@final
class _Arguments(argparse.Namespace):
    """weblink's arguments: the key and URL, which argparse always gives as they're required,
    and the title."""

    key: str
    url: str
    title: str | None = None

    def __init__(self, *, key: str, url: str, **parsed: object) -> None:
        super().__init__(**parsed)
        self.key = key
        self.url = url


def register(subparsers: cli.Subparsers) -> None:
    parser = subparsers.add_command(
        "weblink",
        "link an issue to a web page, such as a pull request",
        _DESCRIPTION,
        _Arguments,
        lambda args: weblink(args.key, args.url, args.title),
    )
    _ = parser.add_argument("key", help="the issue's key, such as WEB-12")
    _ = parser.add_argument("url", help="the page's URL, http or https")
    _ = parser.add_argument("title", nargs="?", help="what the link reads; the URL unless given")


def weblink(key: str, url: str, title: str | None = None) -> Done | NothingToDo:
    url = url.strip()
    parts = urllib.parse.urlsplit(url)
    if parts.scheme.lower() not in ("http", "https") or not parts.netloc:
        raise Precondition(
            f"{url!r} isn't a web address.", "Give one starting http:// or https://."
        )
    title = title or url
    jira, key, found = web_links_to(key, url)
    if any(at(link, "object", "title") == title for link in found):
        return NothingToDo(f"{key} already links to {url}.")
    if found:
        jira.retitle_web_link(key, found[0], title)
        return Done(f"Retitled {key}'s link to {url}: {title}.", jira.issue_link(key).url)
    jira.add_web_link(key, url, title)
    return Done(f"Linked {key} to {url}.", jira.issue_link(key).url)


def web_links_to(key: str, url: str) -> tuple[api.Jira, str, list[dict[str, object]]]:
    """The site, the issue's key, and its web links to url. Raises Precondition when the issue
    isn't there."""
    settings = config.load()
    key = keys.issue_key(key, settings.space)
    jira = session.connect(settings)
    _ = session.fetch(jira, key)
    return (
        jira,
        key,
        [link for link in jira.web_links(key) or [] if at(link, "object", "url") == url],
    )
