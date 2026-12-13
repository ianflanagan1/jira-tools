"""The images pasted into a Claude Code session, as files to upload.

Claude Code keeps a pasted image only in the session's transcript, as base64 in the user's
message, not as a file: <config>/projects/<project>/<session id>.jsonl, where <config> is
CLAUDE_CONFIG_DIR or ~/.claude. They're numbered in the order they were pasted, from 1, which
Claude can count as it reads the conversation; the prompt's own labels, [Image #2], needn't
match, since Claude Code doesn't always number from 1. Images Claude read from files, and those
in subagents' sidechains, aren't pasted ones.
"""

import base64
import binascii
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import final

import msgspec
from cli_kit.outcome import Precondition

from jira_tools.json_values import as_mapping, at, decode, mapping, mappings, text

EXTENSIONS = {"image/png": "png", "image/jpeg": "jpg", "image/gif": "gif", "image/webp": "webp"}


@final
@dataclass(frozen=True)
class Image:
    number: int
    media_type: str
    content: bytes

    @property
    def name(self) -> str:
        return f"pasted-image-{self.number}.{EXTENSIONS.get(self.media_type, 'png')}"


def images(session: str) -> list[Image]:
    """The images pasted in session, in order. Raises Precondition when there's no such
    session."""
    found: list[Image] = []
    for line in transcript(session).read_text().splitlines():
        try:
            entry = as_mapping(decode(line.encode()))
        except msgspec.DecodeError:
            continue
        if entry is None or entry.get("type") != "user" or entry.get("isSidechain"):
            continue
        for block in mappings(at(entry, "message", "content")):
            if not _pasted(block):
                continue
            source = mapping(block.get("source"))
            try:
                data = base64.b64decode(text(source.get("data")), validate=True)
            except (binascii.Error, ValueError):
                continue
            media_type = source.get("media_type", "image/png")
            found.append(Image(len(found) + 1, text(media_type), data))
    return found


def transcript(session: str) -> Path:
    """The session's transcript. Raises Precondition when session isn't an id, or there's none."""
    if not re.fullmatch(r"[0-9A-Za-z-]+", session):
        raise Precondition(f"{session!r} isn't a session id.")
    config = Path(os.environ.get("CLAUDE_CONFIG_DIR") or Path.home() / ".claude")
    if found := sorted((config / "projects").glob(f"*/{session}.jsonl")):
        return found[0]
    raise Precondition(f"No Claude Code session {session}.")


def _pasted(block: Mapping[str, object]) -> bool:
    source = as_mapping(block.get("source"))
    return (
        block.get("type") == "image"
        and source is not None
        and source.get("type") == "base64"
        and isinstance(source.get("data"), str)
    )
