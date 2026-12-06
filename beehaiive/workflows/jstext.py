"""Readers of JavaScript text that the script modules share: comment lines,
comment words joined into paragraphs, a line's indent, and the calls a piece
of code makes."""

from __future__ import annotations

import re

# A call of a plain name: `prep(...)`, but not `args.prep(...)`.
CALLS = re.compile(r"(?<![\w$.])([A-Za-z_$][\w$]*)\s*\(")


def comment_text(line: str) -> str | None:
    """A comment line's words, or None when the line is no comment."""
    stripped = line.strip()
    for marker in ("//", "/**", "/*", "*/", "*"):
        if stripped.startswith(marker):
            return stripped.removeprefix(marker).removesuffix("*/").strip()
    return None


def join_words(words: list[str]) -> str:
    """Comment lines as text: lines join with spaces, and an empty line
    starts a new paragraph."""
    paragraphs: list[list[str]] = [[]]
    for word in words:
        if word:
            paragraphs[-1].append(word)
        elif paragraphs[-1]:
            paragraphs.append([])
    return "\n\n".join(" ".join(p) for p in paragraphs if p)


def indent(line: str) -> int:
    return len(line) - len(line.lstrip())
