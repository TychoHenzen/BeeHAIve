"""Name a failure that running the work again later would likely fix.

Most failures on this machine are the network or GitHub's rate limit rather
than the work itself. Those read as a fixed sentence marked transient.
"""

from __future__ import annotations

import re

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

# Checked in order against a failure's error. The first match names the cause.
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


def known_cause(error: str) -> str | None:
    """The fixed sentence for a transient failure that `error` reports, or None
    when `error` reports none of them."""
    return next((text for pattern, text in _KNOWN if pattern.search(error)), None)
