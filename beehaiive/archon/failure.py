"""Say in one short sentence why a failed Archon run failed.

Archon records a node_failed event each time a node fails, with that node's
own error, its exit code, its failure kind and whether its output was cut.
The first node that failed on its own account is where the run went wrong,
so the cause is read from that node's last attempt. A loop group that failed
only because a node inside it did ("child_failed") adds nothing. The run's
own error is no help there: it nests every failure into one long sentence.

A run that failed before any node ran, such as one whose workspace could not
be made, has no node_failed event, and its own error is a single sentence.

Most failures on this machine are the network or GitHub's rate limit rather
than the work itself. Those read as a fixed sentence marked transient.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass

from ..records import Record, as_dict, dig, get_str

_LIMIT = 160
# ASSUMPTION: Archon starts a node's error with "<Kind> node '<id>' failed",
# then " at iteration N" or " [exit N]", then ": ". An agent node's error
# starts with "Node '<id>' failed: ".
_PREFIX = re.compile(
    r"^(?:[\w-]+ )?node '[^']+' failed"
    r"(?: at iteration \d+)?(?: \[exit (?P<exit>-?\d+)\])?:\s*",
    re.I,
)
# ASSUMPTION: a script node's error holds its stderr after a "[stderr]" line
# and its stdout after a "[stdout]" line, and Archon keeps only the last 1000
# characters of the stderr. Every failed script on this machine shows both.
_STDERR = "[stderr]\n"
_STDOUT = "\n[stdout]\n"
_STDERR_KEPT = 1000
# A line that opens, continues or closes a JSON document, or a section marker.
_NOT_A_MESSAGE = tuple('{}[]"')
# Archon writes some run errors as markdown: "**Error:** Could not ...".
_MARKDOWN_LABEL = re.compile(r"^\*\*[^*]+:\*\*\s*")


@dataclass(frozen=True)
class Cause:
    """Why a run failed: a short sentence, the node it failed in, and whether
    running it again later would likely work."""

    text: str
    node: str | None
    transient: bool


# ASSUMPTION: gh, like any Go program, writes a request to GitHub's API that
# never got an answer as Get "https://api.github.com/...": <error>, on one
# line. Only the network errors below count: the connection dropped (EOF),
# timed out, was reset or refused, or the name did not resolve. An HTTP error
# status is written differently and stays a real failure.
_GITHUB_NETWORK = (
    r'"https://api\.github\.com[^"]*":[^\n]*?'
    r"(?:\bEOF\b|time(?:d )?out|deadline exceeded|connection reset|"
    r"connection refused|no such host)"
)

# Checked in order against the failed node's error. The first match names the
# cause.
_KNOWN: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"rate limit", re.I), "GitHub's API rate limit ran out"),
    (
        re.compile(
            r"error connecting to api\.github\.com|githubstatus\.com|"
            + _GITHUB_NETWORK,
            re.I,
        ),
        "GitHub could not be reached",
    ),
    (
        re.compile(
            r"can't reach the api server|ENOTFOUND|ECONNRESET|ETIMEDOUT|"
            r"provider reported transient|overloaded",
            re.I,
        ),
        "The model API could not be reached",
    ),
)


def failure_cause(run: Record, events: Iterable[object] = ()) -> Cause | None:
    """Why `run` (Archon's run detail) failed, read from its `events`."""
    data = _failed_node(events)
    if data is None:
        return _run_cause(run)
    error = (get_str(data, "error") or "").strip()
    node = get_str(as_dict(data.get("node")), "id")
    known = _known(error)
    if known is not None:
        return Cause(known, node, transient=True)
    transient = "transient" in (
        get_str(data, "failure_kind"),
        get_str(as_dict(data.get("provider_failure")), "class"),
    )
    prefix = _PREFIX.match(error)
    detail = error[prefix.end() :] if prefix else error
    reason = _reason(_sections(detail, data.get("node_output_truncated") is True))
    if not reason:
        code = _exit_code(data, prefix)
        reason = "Failed" if code is None else f"Exited with code {code}"
    return Cause(_shorten(reason), node, transient)


def _failed_node(events: Iterable[object]) -> Record | None:
    """The data of the last attempt of the first node that failed on its own
    account, or None when no node failed."""
    failed = [
        event
        for event in map(as_dict, events)
        if event is not None
        and get_str(event, "event_type") == "node_failed"
        and dig(event, "data", "failure_kind") != "child_failed"
    ]
    if not failed:
        return None
    failed.sort(key=_order)
    step = failed[0].get("step_name")
    attempts = [event for event in failed if event.get("step_name") == step]
    return as_dict(attempts[-1].get("data")) or {}


def _order(event: Record) -> int:
    value = event.get("event_order")
    return value if isinstance(value, int) else 0


def _run_cause(run: Record) -> Cause | None:
    record = as_dict(run.get("terminal_record"))
    error = (
        get_str(record, "error") or get_str(as_dict(run.get("metadata")), "error") or ""
    ).strip()
    if not error:
        return None
    node = get_str(record, "first_failed_node")
    known = _known(error)
    if known is not None:
        return Cause(known, node, transient=True)
    first_line = _MARKDOWN_LABEL.sub("", error.splitlines()[0], count=1)
    return Cause(_shorten(first_line), node, False)


def _known(error: str) -> str | None:
    return next((text for pattern, text in _KNOWN if pattern.search(error)), None)


def _sections(detail: str, truncated: bool) -> list[tuple[str, bool]]:
    """The parts of a node's output in the order a reason is looked for, each
    with whether Archon cut it from the front."""
    if not detail.startswith(_STDERR):
        return [(detail, truncated)]
    stderr, _, stdout = detail[len(_STDERR) :].partition(_STDOUT)
    return [(stderr, len(stderr) >= _STDERR_KEPT), (stdout, False)]


def _reason(sections: list[tuple[str, bool]]) -> str:
    """The first line a person wrote as a message. A part cut from the front
    starts mid-line, so its first line is skipped. Indented lines are the
    details under a message, such as a stack trace."""
    for text, cut in sections:
        lines = text.splitlines()
        for line in lines[1:] if cut else lines:
            if (
                line.strip()
                and not line[0].isspace()
                and not line.startswith(_NOT_A_MESSAGE)
            ):
                return line.strip()
    return ""


def _exit_code(data: Record, prefix: re.Match[str] | None) -> int | None:
    value = data.get("exit_code")
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    found = prefix.group("exit") if prefix else None
    return int(found) if found else None


def _shorten(text: str) -> str:
    return text if len(text) <= _LIMIT else text[: _LIMIT - 3].rstrip() + "..."
