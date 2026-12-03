"""Turn the error text of a failed Archon run into a short cause a person reads.

Archon nests a failure as one long sentence: the workflow failed because a
loop group failed because a node failed because a command printed something.
Only the innermost part says what went wrong, and most failures on this
machine are the network or GitHub's rate limit rather than the work itself.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

# ASSUMPTION: Archon words a node failure as "<Kind> node '<id>' failed", then
# " [exit N]" for a command or " at iteration N" for a loop group, then ": ".
_NODE_FAILED = re.compile(
    r"\bnode '(?P<node>[^']+)' failed"
    r"(?P<loop> at iteration \d+)?(?: \[exit \d+\])?:\s*",
    re.I,
)
# A node that fails because another one did repeats that failure in brackets;
# it says nothing new, so the reading stops before it.
_NEXT_NODE = re.compile(r";\s*'[^']+':\s")
_LIMIT = 160


@dataclass(frozen=True)
class Cause:
    """Why a run failed: a short sentence, the node it failed in, and whether
    running it again later would likely work."""

    text: str
    node: str | None
    transient: bool


# Checked in order against the whole error. The first match names the cause.
_KNOWN: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"rate limit", re.I), "GitHub's API rate limit ran out"),
    (
        re.compile(r"error connecting to api\.github\.com|githubstatus\.com", re.I),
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


def failure_cause(error: str | None, first_failed: str | None = None) -> Cause | None:
    if not error or not error.strip():
        return None
    node, detail = _innermost(error)
    node = node or first_failed
    # The node that failed first decides. A later node that failed on its own
    # account, such as a closing step that could not reach GitHub either, is
    # only read when the first one says nothing known.
    for text_to_read in (detail, error):
        for pattern, text in _KNOWN:
            if pattern.search(text_to_read):
                return Cause(text, node, transient=True)
    return Cause(_shorten(detail or error), node, transient=False)


def _innermost(error: str) -> tuple[str | None, str]:
    """The deepest node that is not a loop group, and what it printed."""
    found: tuple[str | None, str] = (None, "")
    for match in _NODE_FAILED.finditer(error):
        if match.group("loop"):
            continue
        rest = error[match.end() :]
        stop = _NEXT_NODE.search(rest)
        found = (match.group("node"), rest[: stop.start()] if stop else rest)
        break
    return found


def _shorten(text: str) -> str:
    line = next((part.strip() for part in text.splitlines() if part.strip()), "")
    return line if len(line) <= _LIMIT else line[: _LIMIT - 3].rstrip() + "..."
