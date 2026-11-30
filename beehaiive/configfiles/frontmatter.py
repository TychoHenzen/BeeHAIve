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


def frontmatter(text: str) -> dict[str, str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    fields: dict[str, str] = {}
    parent: str | None = None
    block: str | None = None
    block_indent = 0
    block_lines: list[str] = []

    def finish_block() -> None:
        nonlocal block
        if block is not None:
            fields[block] = " ".join(part for part in block_lines if part)
        block = None
        block_lines.clear()

    for line in lines[1:MAX_LINES]:
        if line.strip() == "---":
            break
        indent = len(line) - len(line.lstrip(" \t"))
        indented = indent > 0
        if block is not None and (indent > block_indent or not line.strip()):
            block_lines.append(line.strip())
            continue
        finish_block()
        key, colon, value = line.strip().partition(":")
        if not colon or not key or key.startswith("#"):
            continue
        if not indented:
            parent = None
        name = f"{parent}.{key}" if indented and parent else key
        value = value.strip()
        if value in ("|", ">", "|-", ">-", "|+", ">+"):
            block, block_indent = name, indent
        elif value:
            fields[name] = _unquote(value)
        elif not indented:
            parent = key
    finish_block()
    return fields
