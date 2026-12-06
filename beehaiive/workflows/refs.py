"""Where a node's data comes from: the substitutions written in its fields.

Archon substitutes `$node.output.field` (and `$LOOP_PREV.node.output.field`),
`$INPUTS.name` and `$ARTIFACTS_DIR` into a node's shell, conditions, `with:`
values and prompts. Each one is a channel: a node's output read by another
node, an input of the workflow, or a file in the run's artifacts folder that
one node writes and another reads.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from ..records import Record, as_dict, as_list

_OUTPUT = re.compile(
    r"\$(?:LOOP_PREV\.)?([A-Za-z_][\w-]*)\.output(?:\.([A-Za-z_]\w*))?"
)
_INPUT = re.compile(r"\$INPUTS\.([A-Za-z_]\w*)|\$\{?INPUTS_([A-Z0-9_]+)\}?")
_ARTIFACT = re.compile(r"""\$\{?ARTIFACTS_DIR\}?/([^\s"'`;|&)]+)""")
# Keys whose values hold another node or say nothing about data.
_SKIP = frozenset({"id", "nodes", "depends_on", "output_format", "description"})


@dataclass(frozen=True)
class Ref:
    """One read: `kind` is "output", "input" or "artifact"; `source` the node,
    input or artifact path; `field` the output field, or "" for the whole
    output; `where` the key it was written in, such as "when" or "with.issue"."""

    kind: str
    source: str
    field: str
    where: str


def readable_path(path: str) -> str:
    """An artifact path with its substitutions shown as {node.field}."""
    path = _OUTPUT.sub(
        lambda m: "{" + m.group(1) + ("." + m.group(2) if m.group(2) else "") + "}",
        path,
    )
    return _INPUT.sub(lambda m: "{" + (m.group(1) or m.group(2).lower()) + "}", path)


def refs_in(text: str, where: str) -> list[Ref]:
    found: list[Ref] = []
    for match in _OUTPUT.finditer(text):
        found.append(Ref("output", match.group(1), match.group(2) or "", where))
    for match in _INPUT.finditer(text):
        name = match.group(1) or match.group(2).lower()
        found.append(Ref("input", name, "", where))
    for match in _ARTIFACT.finditer(text):
        found.append(
            Ref("artifact", readable_path(match.group(1)).rstrip("/"), "", where)
        )
    return found


def node_refs(node: Record) -> list[Ref]:
    """Every read in a node's own fields, once each. A loop group's member
    nodes are nodes of their own, so their reads are not the group's."""
    found: list[Ref] = []

    def walk(value: object, where: str) -> None:
        if isinstance(value, str):
            found.extend(refs_in(value, where))
            return
        record = as_dict(value)
        if record is not None:
            for key, inner in record.items():
                if key not in _SKIP:
                    walk(inner, f"{where}.{key}" if where else key)
            return
        for inner in as_list(value):
            walk(inner, where)

    walk(node, "")
    unique: dict[tuple[str, str, str, str], Ref] = {}
    for ref in found:
        unique.setdefault((ref.kind, ref.source, ref.field, ref.where), ref)
    return list(unique.values())


def _as_text(value: object) -> str:
    """An enum value as a condition compares it: Archon turns an output into
    text, so YAML's false is "false", never Python's "False"."""
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        # ASSUMPTION: Archon writes a null output as JavaScript does, "null".
        return "null"
    return str(value)


def produced(node: Record) -> list[Record]:
    """The fields a node's output_format declares, with each one's type and
    the values an enum allows."""
    schema = as_dict(node.get("output_format"))
    properties = as_dict(schema.get("properties")) if schema else None
    if properties is None:
        return []
    required = {
        str(name) for name in as_list(schema.get("required") if schema else None)
    }
    fields: list[Record] = []
    for name, spec in properties.items():
        described = as_dict(spec) or {}
        kind = described.get("type")
        fields.append(
            {
                "field": name,
                "type": kind if isinstance(kind, str) else "",
                "enum": [_as_text(v) for v in as_list(described.get("enum"))],
                "required": name in required,
            }
        )
    return fields
