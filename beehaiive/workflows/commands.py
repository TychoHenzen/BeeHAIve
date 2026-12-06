"""What a command node asks its agent to do, read from the command file.

A command node names a Markdown prompt, such as `command: assess`. In the
dod-guard packs each workflow keeps its commands in a `commands/` folder beside
its YAML, which is why three workflows can each have their own `repair`.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

_NAME = re.compile(r"[A-Za-z0-9][\w.-]{0,127}")
_MAX_BYTES = 256 * 1024


@dataclass(frozen=True)
class CommandDoc:
    """`file` is relative to the workflows folder; `title` is the prompt's
    first heading and `summary` the paragraph after it."""

    name: str
    file: str
    title: str
    summary: str
    text: str


def find_command(
    name: str, workflow_file: Path, pack: Path, root: Path
) -> CommandDoc | None:
    if not _NAME.fullmatch(name):
        return None
    # ASSUMPTION: Archon looks in the workflow's own commands/ folder first and
    # then in its pack's; three dod-guard workflows each keep a repair.md there.
    for folder in (workflow_file.parent / "commands", pack / "commands"):
        path = folder / f"{name}.md"
        try:
            if not path.is_file() or path.stat().st_size > _MAX_BYTES:
                continue
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            continue
        title, summary = _heading(text)
        return CommandDoc(name, path.relative_to(root).as_posix(), title, summary, text)
    return None


def _heading(text: str) -> tuple[str, str]:
    lines = text.splitlines()
    if lines and lines[0].strip() == "---":
        # Front matter: skip to the line after its closing fence.
        closing = next(
            (at for at in range(1, len(lines)) if lines[at].strip() == "---"), 0
        )
        lines = lines[closing + 1 :]
    title = ""
    paragraph: list[str] = []
    for line in lines:
        stripped = line.strip()
        if not title and stripped.startswith("#"):
            title = stripped.lstrip("#").strip()
            continue
        if not stripped:
            if paragraph:
                break
            continue
        # A later heading ends the summary and is never part of it.
        if stripped.startswith("#"):
            break
        paragraph.append(stripped)
    return title, " ".join(paragraph)
