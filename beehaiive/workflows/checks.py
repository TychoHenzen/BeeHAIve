"""Mistakes a workflow's own text shows, found without asking Archon.

Archon's validator checks that a workflow will load. These checks look at what
the map already knows about data: a condition that tests a value its producer
can never give, a read of a field no node declares, a dependency on a node
that does not exist, and an output nobody in the workflow reads.
"""

from __future__ import annotations

import re
from collections.abc import Iterator

from ..records import Record, as_dict, as_list

_TEST = re.compile(r"\$([A-Za-z_][\w-]*)\.output\.([A-Za-z_]\w*)\s*(==|!=)\s*'([^']*)'")


def _all(nodes: list[Record]) -> Iterator[Record]:
    for node in nodes:
        yield node
        yield from _all([as_dict(c) or {} for c in as_list(node.get("children"))])


def _fields(node: Record) -> dict[str, list[str]]:
    """A node's declared output fields, each with the values its enum allows."""
    found: dict[str, list[str]] = {}
    for item in as_list(node.get("produces")):
        field = as_dict(item) or {}
        found[str(field.get("field"))] = [str(v) for v in as_list(field.get("enum"))]
    return found


def check(nodes: list[Record], returns: str) -> list[Record]:
    every = list(_all(nodes))
    fields = {str(n.get("id")): _fields(n) for n in every}
    found: list[Record] = []

    def say(level: str, node: str, message: str) -> None:
        found.append({"level": level, "node": node, "message": message})

    read: set[tuple[str, str]] = set()
    for node in every:
        me = str(node.get("id"))
        for dep in as_list(node.get("dependsOn")):
            if str(dep) not in fields:
                say(
                    "error",
                    me,
                    f"It depends on {dep}, but this workflow has no node {dep}.",
                )
        for item in as_list(node.get("reads")):
            ref = as_dict(item) or {}
            if ref.get("kind") != "output":
                continue
            source, field = str(ref.get("source")), str(ref.get("field"))
            read.add((source, field))
            declared = fields.get(source)
            if declared is None:
                say(
                    "warning",
                    me,
                    f"It reads {source}'s output, but this workflow has no node "
                    f"{source}.",
                )
            elif field and declared and field not in declared:
                say(
                    "warning",
                    me,
                    f"It reads {source}.{field}, which {source}'s output_format "
                    "does not declare.",
                )
        for source, field, _, value in _TEST.findall(str(node.get("when") or "")):
            allowed = fields.get(source, {}).get(field) or []
            if allowed and value not in allowed:
                choices = ", ".join(allowed)
                say(
                    "warning",
                    me,
                    f"Its condition tests {source}.{field} for '{value}', which "
                    f"{source} never gives (its output_format allows {choices}).",
                )
    for source, declared in fields.items():
        if source == returns or (source, "") in read:
            continue
        for field in declared:
            if (source, field) not in read:
                say("info", source, f"Nothing in this workflow reads {source}.{field}.")
    return found
