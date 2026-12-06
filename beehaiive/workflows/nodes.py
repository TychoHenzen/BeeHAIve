"""One workflow node as the Workflows page shows it.

Each node says what kind it is, why it is there (the comment above it), what
it does (its script's or command's own description), when it runs, what it
reads, what it produces and which settings it runs with. A loop group carries
its member nodes, and an include names the workflow it runs, so the page can
open that workflow in place instead of hiding it behind one box.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from pathlib import Path

from ..records import Record, as_dict, as_list
from .commands import find_command
from .refs import node_refs, produced
from .scripts import ScriptReader, started_in
from .spans import Span

KINDS = (
    "bash",
    "script",
    "command",
    "prompt",
    "include",
    "loop_group",
    "loop",
    "approval",
    "wait",
    "cancel",
)
# Keys the page shows in their own sections, so "Runs with" lists the rest.
_OWN = frozenset(
    {"id", "depends_on", "when", "trigger_rule", "output_format", "with", *KINDS}
)
_SHORT = 160


@dataclass(frozen=True)
class Place:
    """Where a workflow file lives: `pack` is the folder $PACK_DIR names and
    `root` the workflows folder every shown path is relative to. A workflow
    Archon serves without a file has none of them."""

    file: Path | None
    pack: Path | None
    root: Path | None
    lines: tuple[str, ...]


def build_node(
    node: Record, span: Span | None, place: Place, scripts: ScriptReader | None
) -> Record:
    kind = next((k for k in KINDS if k in node), "unknown")
    body = _body(node, kind)
    what = _what(node, kind, body, place, scripts)
    starts = set(as_list(what.get("starts"))) | started_in(body)
    group = as_dict(node.get("loop_group"))
    children = [as_dict(n) or {} for n in as_list(group.get("nodes"))] if group else []
    child_spans = span.children if span else ()
    return {
        "id": str(node.get("id") or ""),
        "kind": kind,
        "why": span.why if span else "",
        "notes": [{"key": n.key, "text": n.text} for n in span.notes] if span else [],
        "lines": [span.first, span.start, span.end] if span else None,
        "dependsOn": [str(d) for d in as_list(node.get("depends_on"))],
        "when": _text(node.get("when")),
        "triggerRule": _text(node.get("trigger_rule")),
        "reads": [asdict(ref) for ref in node_refs(node)],
        "produces": produced(node),
        "settings": _settings(node),
        "body": body,
        "what": what,
        "include": _include(node) if kind == "include" else None,
        "loop": _loop(group, place, scripts) if group else None,
        "children": [
            build_node(
                child,
                child_spans[at] if at < len(child_spans) else None,
                place,
                scripts,
            )
            for at, child in enumerate(children)
        ],
        "starts": sorted(str(s) for s in starts),
        "source": _source(span, place.lines),
    }


def _text(value: object) -> str:
    return value if isinstance(value, str) else ""


def _short(value: object) -> str:
    """A setting's value on one line, as YAML's flow style would write it."""
    items = as_list(value)
    if items or value == []:
        return "[" + ", ".join(_short(v) for v in items) + "]"
    record = as_dict(value)
    if record is not None:
        return "{" + ", ".join(f"{k}: {_short(v)}" for k, v in record.items()) + "}"
    if isinstance(value, bool):
        return "true" if value else "false"
    text = "null" if value is None else str(value)
    return text if len(text) <= _SHORT else text[: _SHORT - 3] + "..."


def _settings(node: Record) -> list[list[str]]:
    return [[key, _short(value)] for key, value in node.items() if key not in _OWN]


def _body(node: Record, kind: str) -> str:
    if kind in ("bash", "script", "prompt"):
        return _text(node.get(kind))
    return ""


def _first_line(text: str) -> str:
    """The first line of shell that does something: not a comment, not
    `set -euo pipefail`."""
    for line in text.splitlines():
        stripped = line.strip()
        if (
            stripped
            and not stripped.startswith("#")
            and not stripped.startswith("set -")
        ):
            return stripped
    return ""


def _what(
    node: Record, kind: str, body: str, place: Place, scripts: ScriptReader | None
) -> Record:
    if kind == "bash":
        docs = scripts.calls(body, place.pack) if scripts and place.pack else []
        if docs:
            # The first script says what the node does; every script it runs
            # counts for the workflows it starts.
            first, *others = docs
            return {
                "kind": "script",
                **asdict(first),
                "starts": sorted({name for doc in docs for name in doc.starts}),
                "others": [
                    {
                        "file": doc.file,
                        "command": doc.command,
                        "function": doc.function,
                        "doc": doc.doc,
                    }
                    for doc in others
                ],
            }
        return {"kind": "shell", "summary": _first_line(body)}
    if kind == "script":
        return {
            "kind": "inline",
            "runtime": _text(node.get("runtime")),
            "summary": _first_line(body),
        }
    if kind == "command":
        name = _text(node.get("command"))
        found = None
        if place.file and place.pack and place.root:
            found = find_command(name, place.file, place.pack, place.root)
        if found is None:
            return {"kind": "command", "name": name, "missing": place.file is not None}
        return {"kind": "command", **asdict(found), "missing": False}
    if kind == "prompt":
        return {"kind": "prompt", "summary": _first_line(body)}
    if kind == "include":
        return {"kind": "include", "workflow": _text(node.get("include"))}
    value = node.get(kind)
    return {"kind": kind, "summary": _short(value) if value is not None else ""}


def _include(node: Record) -> Record:
    given = as_dict(node.get("with")) or {}
    return {
        "workflow": _text(node.get("include")),
        "with": {k: _short(v) for k, v in given.items()},
    }


def _loop(group: Record, place: Place, scripts: ScriptReader | None) -> Record:
    until = _text(group.get("until_bash")) or _text(group.get("until"))
    doc = scripts.call(until, place.pack) if scripts and place.pack and until else None
    return {
        "until": until,
        "untilDoc": doc.doc if doc else "",
        "untilFile": doc.file if doc else "",
        "untilCommand": doc.command if doc else "",
        "max": group.get("max_iterations"),
        "onExhausted": _text(group.get("on_exhausted")),
        "freshContext": group.get("fresh_context"),
    }


def _source(span: Span | None, lines: tuple[str, ...]) -> str:
    if span is None or not lines:
        return ""
    return "\n".join(lines[span.first - 1 : span.end])
