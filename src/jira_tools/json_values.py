"""Reading JSON whose shape isn't fixed, such as Jira's answers, the fields of an issue and ADF
documents, as typed values.

JSON is decoded as object, and each function here reads a part of it as the kind of value it
should be. A part that's missing, or of another kind, reads as an empty one, or None, as a field
Jira leaves out when it has no value does.
"""

import msgspec


def decode(data: bytes) -> object:
    """The JSON value data holds. Raises msgspec.DecodeError when it isn't JSON."""
    return msgspec.json.decode(data, type=object)


def mapping(value: object) -> dict[str, object]:
    """value as a JSON object, or an empty one when it isn't one."""
    return as_mapping(value) or {}


def as_mapping(value: object) -> dict[str, object] | None:
    """value as a JSON object, or None when it isn't one."""
    try:
        return msgspec.convert(value, type=dict[str, object])
    except msgspec.ValidationError:
        return None


def listed(value: object) -> list[object]:
    """value as a JSON array, or an empty one when it isn't one."""
    return as_listed(value) or []


def mappings(value: object) -> list[dict[str, object]]:
    """The objects in value, a JSON array of them; empty when it isn't an array."""
    return [found for item in listed(value) if (found := as_mapping(item)) is not None]


def at(value: object, *path: str) -> object:
    """The value under each name of path in turn, from value; None where one is missing."""
    for name in path:
        value = mapping(value).get(name)
    return value


def text(value: object) -> str:
    """value when it's a string, otherwise an empty one."""
    return value if isinstance(value, str) else ""


def as_text(value: object) -> str | None:
    """value when it's a string, otherwise None."""
    return value if isinstance(value, str) else None


def number(value: object) -> int | float | None:
    """value when it's a number, but not a boolean, otherwise None."""
    if isinstance(value, bool):
        return None
    return value if isinstance(value, int | float) else None


def as_listed(value: object) -> list[object] | None:
    """value as a JSON array, or None when it isn't one."""
    try:
        return msgspec.convert(value, type=list[object])
    except msgspec.ValidationError:
        return None
