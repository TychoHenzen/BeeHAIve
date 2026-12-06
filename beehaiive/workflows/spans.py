"""Where each node of a workflow file sits, and the comments written around it.

A workflow's comments say why a node is there, and parsing YAML throws them
away. So the file is parsed twice over the same text: once for its values, and
once by PyYAML's composer, which gives the line each node starts on. A node
runs until the next one starts, less the blank lines and comments that belong
to the next one, and its comments are then read from the text by line.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import cast

import yaml

from ..records import Record, as_dict

# A key whose value is a block scalar ("bash: |"), so the lines below it that
# are indented further are script or prompt text, and a "#" there is no comment.
_BLOCK_KEY = re.compile(r"^(\s*)(- )?[\w-]+:\s*[|>][-+0-9]*\s*(#.*)?$")
_KEY = re.compile(r"^\s*(?:- )?([\w-]+)\s*:")
# libyaml's loader is several times faster and gives the same marks; plain
# PyYAML stands in where libyaml is missing. Both load only plain data.
_LOADER: type[yaml.SafeLoader] = getattr(yaml, "CSafeLoader", yaml.SafeLoader)


@dataclass(frozen=True)
class Note:
    """A comment inside a node, with the key it sits above ("" when none)."""

    key: str
    text: str


@dataclass(frozen=True)
class Span:
    """One node's lines, 1-based: `first` is the first line of the comment
    above it (or `start` when none), and `end` its last line of its own."""

    first: int
    start: int
    end: int
    why: str
    notes: tuple[Note, ...]
    children: tuple[Span, ...]


@dataclass(frozen=True)
class Parsed:
    data: Record | None
    # In the order of data["nodes"]; empty for a file with no nodes.
    spans: tuple[Span, ...]
    # Why the file could not be read, for the person; None when it could.
    error: str | None


def parse(text: str) -> Parsed:
    try:
        loaded: object = yaml.load(text, Loader=_LOADER)
        # The node tree is read apart from the values: its marks give each
        # node's lines.
        root = _LOADER(text).get_single_node()
    except yaml.YAMLError as error:
        return Parsed(None, (), _problem(error))
    data = as_dict(loaded)
    if data is None or not isinstance(root, yaml.MappingNode):
        return Parsed(None, (), "The file does not hold a YAML mapping.")
    lines = text.splitlines()
    scalar = _scalar_lines(lines)
    nodes = _child(root, "nodes")
    spans = _spans(nodes, lines, scalar, len(lines))
    return Parsed(data, spans, None)


def _problem(error: yaml.YAMLError) -> str:
    if isinstance(error, yaml.MarkedYAMLError):
        mark = error.problem_mark
        where = f" on line {mark.line + 1}" if mark is not None else ""
        return f"The file is not valid YAML{where}: {error.problem or 'unreadable'}."
    return "The file is not valid YAML."


def _child(mapping: yaml.Node, key: str) -> yaml.Node | None:
    if not isinstance(mapping, yaml.MappingNode):
        return None
    pairs = cast(list[tuple[yaml.Node, yaml.Node]], mapping.value)
    return next((value for name, value in pairs if name.value == key), None)


def _line(node: yaml.Node) -> int:
    """The 0-based line a node starts on."""
    return cast(int, node.start_mark.line)


def _spans(
    nodes: yaml.Node | None, lines: list[str], scalar: set[int], limit: int
) -> tuple[Span, ...]:
    if not isinstance(nodes, yaml.SequenceNode):
        return ()
    items = cast(list[yaml.Node], nodes.value)
    found: list[Span] = []
    for at, item in enumerate(items):
        following = _line(items[at + 1]) if at + 1 < len(items) else limit
        found.append(_span(item, lines, scalar, following))
    return tuple(found)


def _span(item: yaml.Node, lines: list[str], scalar: set[int], following: int) -> Span:
    start = _line(item)
    # The "- " that opens the item sits two columns left of its first key.
    dash = max(0, cast(int, item.start_mark.column) - 2)
    end = _last_own_line(lines, scalar, start, following, dash)
    # The same cutoff as the node before uses, so no comment is both its note
    # and this node's why.
    first, why = _comment_above(lines, start, dash)
    group = _child(item, "loop_group")
    inner = _child(group, "nodes") if group is not None else None
    children = _spans(inner, lines, scalar, end + 1)
    # A member node's comments are its own why and notes, not the group's.
    members = {at for child in children for at in range(child.first - 1, child.end)}
    return Span(
        first=first + 1,
        start=start + 1,
        end=end + 1,
        why=why,
        notes=_notes(lines, scalar | members, start, end),
        children=children,
    )


def _indent(line: str) -> int:
    return len(line) - len(line.lstrip())


def _is_comment(line: str) -> bool:
    return line.lstrip().startswith("#")


def _last_own_line(
    lines: list[str], scalar: set[int], start: int, following: int, dash: int
) -> int:
    """The node's last line: blank lines and comments no deeper than its dash
    before the next node belong to that node, or to no node."""
    end = min(following, len(lines)) - 1
    while end > start:
        line = lines[end]
        loose = not line.strip() or (_is_comment(line) and _indent(line) <= dash)
        if end in scalar or not loose:
            break
        end -= 1
    return end


def _comment_above(lines: list[str], start: int, column: int) -> tuple[int, str]:
    first = start
    while first > 0:
        line = lines[first - 1]
        if not (_is_comment(line) and _indent(line) <= column):
            break
        first -= 1
    return first, _prose(lines[first:start])


def _prose(comment_lines: list[str]) -> str:
    """Comment lines as text: lines join with spaces, and a bare "#" line
    starts a new paragraph."""
    paragraphs: list[list[str]] = [[]]
    for line in comment_lines:
        text = line.strip().removeprefix("#").strip()
        if text:
            paragraphs[-1].append(text)
        elif paragraphs[-1]:
            paragraphs.append([])
    return "\n\n".join(" ".join(words) for words in paragraphs if words)


def _notes(
    lines: list[str], skipped: set[int], start: int, end: int
) -> tuple[Note, ...]:
    """The comments inside a node; `skipped` lines hold none of its own."""
    notes: list[Note] = []
    run: list[str] = []
    for at in range(start + 1, end + 1):
        line = lines[at]
        if at not in skipped and _is_comment(line):
            run.append(line)
            continue
        if run:
            key = _KEY.match(line)
            notes.append(Note(key.group(1) if key else "", _prose(run)))
            run = []
    if run:
        notes.append(Note("", _prose(run)))
    return tuple(notes)


def _scalar_lines(lines: list[str]) -> set[int]:
    """The 0-based lines that hold block scalar text rather than YAML."""
    inside: set[int] = set()
    owner: int | None = None
    for at, line in enumerate(lines):
        if owner is not None:
            if not line.strip() or _indent(line) > owner:
                inside.add(at)
                continue
            owner = None
        opened = _BLOCK_KEY.match(line)
        if opened:
            owner = len(opened.group(1)) + (2 if opened.group(2) else 0)
    return inside
