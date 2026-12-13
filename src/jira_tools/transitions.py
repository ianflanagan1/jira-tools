"""The moves an issue's workflow allows it, by the status each goes to, and the fields a move's
screen needs filled in: what jira move, and each command that moves an issue to a stage, check
before moving it."""

from collections.abc import Mapping

from cli_kit.outcome import Precondition

from jira_tools import api
from jira_tools.json_values import mappings, text

# What fills in each field a move can ask for.
HINTS = {
    "resolution": "Give the resolution with --resolution <name>.",
    "comment": "Give the comment as Markdown on stdin.",
}


def transition_to(jira: api.Jira, key: str, current: str, status: str) -> api.Transition | None:
    """The move from current, the issue's status, to status, matched ignoring case; None when
    it's already there. Raises Precondition when its workflow has no such move."""
    wanted = status.strip().casefold()
    if current.casefold() == wanted:
        return None
    transitions = jira.transitions(key)
    if found := next((t for t in transitions if t.status.casefold() == wanted), None):
        return found
    # A workflow that lets every status move to every other offers a move to current too.
    reachable = [t.status for t in transitions if t.status.casefold() != current.casefold()]
    if reachable:
        detail = f"From {current} it can move to: {', '.join(dict.fromkeys(reachable))}."
    else:
        detail = f"Its workflow has no moves from {current}."
    raise Precondition(f"{key} can't move from {current} to {status.strip()}.", detail)


def fields_needed(
    key: str, transition: api.Transition, given: set[str], issue: Mapping[str, object]
) -> Precondition | None:
    """The Precondition that stops a move whose screen requires fields that aren't given, have
    no default value and the issue, its fields issue, has no value for, naming them with the
    values each can take and how to fill them in; None when it needs none."""
    missing = {
        field: meta
        for field, meta in transition.fields.items()
        if meta.get("required")
        and not meta.get("hasDefaultValue")
        and field not in given
        # The issue's comment field holds its comments; a move needs a new one.
        and (field == "comment" or not issue.get(field))
    }
    if not missing:
        return None
    named = "; ".join(_named(meta) for meta in missing.values())
    hints = [
        HINTS.get(field)
        or f"Give {text(meta.get('name', field))} with --field"
        + f" '{text(meta.get('name', field))}=<value>'."
        for field, meta in missing.items()
    ]
    return Precondition(f"Moving {key} to {transition.status} needs: {named}.", *hints)


def check_no_fields_needed(
    key: str, transition: api.Transition, issue: Mapping[str, object], command: str
) -> None:
    """For command, which moves issues without filling in fields: raises Precondition when the
    move needs some, saying to make it with jira move and run command again."""
    if needs := fields_needed(key, transition, set(), issue):
        again = (
            f"Move it with jira move {key} '{transition.status}' and its options, then run"
            + f" {command} again."
        )
        raise Precondition(needs.message, again, *needs.details)


def allowed(field: Mapping[str, object]) -> list[str]:
    """The names of the values field can take: a resolution's or a version's name, or an
    option's value."""
    values = (
        text(value.get("name")) or text(value.get("value"))
        for value in mappings(field.get("allowedValues"))
    )
    return [value for value in values if value]


def _named(field: Mapping[str, object]) -> str:
    """A field a move needs, with the values it can take when Jira lists them."""
    values = allowed(field)
    if values:
        return f"{field.get('name')} ({', '.join(values)})"
    return text(field.get("name", ""))
