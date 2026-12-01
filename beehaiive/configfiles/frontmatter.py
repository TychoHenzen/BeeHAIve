"""The name, description and type at the top of a memory, skill or agent file.

Claude Code reads this front matter leniently: a description often holds an
unquoted colon, which strict YAML refuses. This reader takes `key: value`
lines, one level of nesting (`metadata:` then indented keys, read as
`metadata.type`) and folded or literal blocks, and gives up quietly on
anything else.
"""

from __future__ import annotations

from pathlib import Path

HEAD_BYTES = 8192
MAX_LINES = 80


def head(path: Path, size: int = HEAD_BYTES) -> str:
    """The first size bytes of a file as text; by default enough for front matter."""
    try:
        with path.open("rb") as handle:
            return handle.read(size).decode("utf-8-sig", errors="replace")
    except OSError:
        return ""


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1]
    return value


BLOCK_MARKERS = ("|", ">", "|-", ">-", "|+", ">+")


class _Reader:
    """Reads front matter one line at a time, remembering its nesting."""

    def __init__(self) -> None:
        self.fields: dict[str, str] = {}
        self.parent: str | None = None
        self.block: str | None = None
        self.block_indent = 0
        self.block_lines: list[str] = []

    def feed(self, line: str) -> None:
        indent = len(line) - len(line.lstrip(" \t"))
        if self.block is not None and (indent > self.block_indent or not line.strip()):
            self.block_lines.append(line.strip())
            return
        self.finish_block()
        key, colon, value = line.strip().partition(":")
        if not colon or not key or key.startswith("#"):
            return
        self._field(key, value.strip(), indent)

    def _field(self, key: str, value: str, indent: int) -> None:
        indented = indent > 0
        if not indented:
            self.parent = None
        name = f"{self.parent}.{key}" if indented and self.parent else key
        if value in BLOCK_MARKERS:
            self.block, self.block_indent = name, indent
        elif value:
            self.fields[name] = _unquote(value)
        elif not indented:
            self.parent = key

    def finish_block(self) -> None:
        if self.block is not None:
            self.fields[self.block] = " ".join(p for p in self.block_lines if p)
        self.block = None
        self.block_lines.clear()


def frontmatter(text: str) -> dict[str, str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    reader = _Reader()
    for line in lines[1:MAX_LINES]:
        if line.strip() == "---":
            break
        reader.feed(line)
    reader.finish_block()
    return reader.fields
