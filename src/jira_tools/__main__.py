"""`jira <command> ...`."""

import sys

from cli_kit import cli

from jira_tools.commands import (
    assign,
    attach,
    comment,
    create,
    edit,
    link,
    log,
    mine,
    move,
    stage,
    start,
    tracker,
    unlink,
    unwatch,
    unweblink,
    view,
    watch,
    weblink,
)


def main() -> int:
    """Runs the command named on the command line and returns its exit status."""
    return jira(sys.argv[1:])


def jira(argv: list[str]) -> int:
    """Runs the command argv names, with its arguments, and returns its exit status."""
    return cli.run(
        "jira",
        "File, read, edit, stage, start, move, assign, link, watch, attach to, log time on and"
        + " comment on Jira issues.",
        [
            create,
            view,
            mine,
            start,
            move,
            assign,
            comment,
            attach,
            log,
            watch,
            unwatch,
            edit,
            link,
            unlink,
            weblink,
            unweblink,
            stage,
            tracker,
        ],
        argv,
    )


if __name__ == "__main__":
    sys.exit(main())
