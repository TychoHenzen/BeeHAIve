"""Read what went wrong out of the error Archon records for a failed node.

The error starts with Archon's own sentence naming the node, and the node's
output follows it. The reason is the first line in that output that a person
wrote as a message. A node that wrote no message reads as its exit code.
"""

from __future__ import annotations

import re

from ..records import Record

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
# ASSUMPTION: Archon keeps only the last 2000 characters of any other node's
# output in its error, and marks the cut with node_output_truncated only when
# it also kept the output apart. Three errors of 2026-12-15 were exactly this
# long after Archon's sentence, and one of them carried no mark.
_OUTPUT_KEPT = 2000
# A line that opens, continues or closes a JSON document, or a section marker.
_NOT_A_MESSAGE = tuple('{}[]"')


def node_reason(error: str, data: Record) -> str:
    """What a failed node's `error` says went wrong, or its exit code when the
    node wrote no message. `data` is the data of its node_failed event."""
    output = _PREFIX.sub("", error, count=1)
    truncated = data.get("node_output_truncated") is True or len(output) >= _OUTPUT_KEPT
    message = next(filter(_is_message, _search_order(output, truncated)), None)
    if message is not None:
        return message.strip()
    code = _exit_code(error, data)
    if code is None:
        return "Failed"
    return f"Exited with code {code}"


def _search_order(output: str, truncated: bool) -> list[str]:
    """The lines of a node's output in the order a message is looked for: a
    script's stderr before its stdout."""
    if not output.startswith(_STDERR):
        return _whole_lines(output, truncated)
    stderr, _, stdout = output[len(_STDERR) :].partition(_STDOUT)
    return _whole_lines(stderr, len(stderr) >= _STDERR_KEPT) + stdout.splitlines()


def _whole_lines(text: str, cut: bool) -> list[str]:
    """The lines of `text`, less the first when Archon cut `text` from the
    front, because that line then starts partway through."""
    lines = text.splitlines()
    if cut:
        return lines[1:]
    return lines


def _is_message(line: str) -> bool:
    """Whether a person wrote `line` as a message. An indented line is a detail
    under a message, such as a line of a stack trace."""
    return (
        bool(line.strip())
        and not line[0].isspace()
        and not line.startswith(_NOT_A_MESSAGE)
    )


def _exit_code(error: str, data: Record) -> int | None:
    """The exit code Archon recorded for the node, or else the one its sentence
    names."""
    value = data.get("exit_code")
    if isinstance(value, int) and not isinstance(value, bool):
        return value
    prefix = _PREFIX.match(error)
    if prefix is None or prefix["exit"] is None:
        return None
    return int(prefix["exit"])
