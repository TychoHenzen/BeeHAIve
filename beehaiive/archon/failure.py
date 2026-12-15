"""Say in one short sentence why a failed Archon run failed.

The cause is read from the node the run went wrong in, because the run's own
error is no help there: it nests every failure into one long sentence. A run
that failed before any node ran, such as one whose workspace could not be
made, has no failed node, and its own error is a single sentence.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace

from ..records import Record, as_dict, get_str
from .failed_node import failed_node
from .known_causes import known_cause
from .node_error import node_reason

_LIMIT = 160
# The whole message is kept this far, for a page with room to show it.
_DETAIL_LIMIT = 1200
# Archon writes some run errors as markdown: "**Error:** Could not ...".
_MARKDOWN_LABEL = re.compile(r"^\*\*[^*]+:\*\*\s*")


@dataclass(frozen=True)
class Cause:
    """Why a run failed: a short sentence, the node it failed in, and whether
    running it again later would likely work. `detail` is the message the
    sentence was read from, at greater length, when it says more than `text`."""

    text: str
    node: str | None
    transient: bool
    detail: str = field(default="", compare=False)


def failure_cause(run: Record, events: Iterable[object] = ()) -> Cause | None:
    """Why `run` (Archon's run detail) failed, read from its `events`."""
    data = failed_node(events)
    if data is None:
        return _run_cause(run)
    return _node_cause(data)


def _node_cause(data: Record) -> Cause:
    error = (get_str(data, "error") or "").strip()
    node = get_str(as_dict(data.get("node")), "id")
    transient = "transient" in (
        get_str(data, "failure_kind"),
        get_str(as_dict(data.get("provider_failure")), "class"),
    )
    return _known_or(error, _read(node_reason(error, data), node, transient))


def _run_cause(run: Record) -> Cause | None:
    record = as_dict(run.get("terminal_record"))
    error = (
        get_str(record, "error") or get_str(as_dict(run.get("metadata")), "error") or ""
    ).strip()
    if not error:
        return None
    first_line = _MARKDOWN_LABEL.sub("", error.splitlines()[0], count=1)
    node = get_str(record, "first_failed_node")
    return _known_or(error, _read(first_line, node, False))


def _known_or(error: str, read: Cause) -> Cause:
    """The known cause `error` reports, or else `read`, the cause read from
    the error's own words. A known cause keeps those words as its detail."""
    known = known_cause(error)
    if known is None:
        return read
    detail = read.detail or read.text
    return replace(read, text=known.text, transient=known.transient, detail=detail)


def _read(message: str, node: str | None, transient: bool) -> Cause:
    """A cause in the words of `message`, whole in `detail` when `text` had to
    cut it."""
    text = _shorten(message, _LIMIT)
    detail = "" if text == message else _shorten(message, _DETAIL_LIMIT)
    return Cause(text, node, transient, detail)


def _shorten(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    return text[: limit - 3].rstrip() + "..."
