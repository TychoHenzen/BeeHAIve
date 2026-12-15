"""Name a failure whose cause is known from its error alone.

Most failures on this machine are the network or GitHub's rate limit rather
than the work itself. Those read as a fixed sentence marked transient, because
running the work again later would likely fix them. A gh token that lacks a
scope is known too, and it is not transient: every run fails the same way
until someone adds the scope, so its sentence says how.
"""

from __future__ import annotations

import re
from dataclasses import dataclass


@dataclass(frozen=True)
class Known:
    """A known cause: its sentence, and whether running again would fix it."""

    text: str
    transient: bool


# ASSUMPTION: gh, like any Go program, writes a request to GitHub's API that
# never got an answer as Get "https://api.github.com/...": <error>, on one
# line. Only the network errors below count: the connection dropped (EOF),
# timed out, was reset or refused, or the name did not resolve. An HTTP error
# status is written differently and stays a real failure. Windows names a
# dropped connection by its own call, wsarecv or connectex. git words the same
# failures as: unable to access 'https://github.com/...': <error>.
_GITHUB_NETWORK = (
    r'"https://api\.github\.com[^"]*":[^\n]*?'
    r"(?:\bEOF\b|time(?:d )?out|deadline exceeded|connection reset|"
    r"connection refused|no such host|wsarecv|wsasend|connectex)|"
    r"unable to access 'https://github\.com[^']*':[^\n]*?"
    r"(?:could not resolve host|(?:recv|send) failure|failed to connect|"
    r"could not connect|timed out|timeout|connection)"
)

# ASSUMPTION: GitHub's GraphQL API refuses a field the token may not read with
# "The '<field>' field requires one of the following scopes: ['<scope>']", and
# `gh auth refresh -s <scope>` adds that scope to gh's token (gh's own help).
# It comes first because it outlasts any network trouble in the same error.
_MISSING_SCOPE = r"requires one of the following scopes: \['(?P<scope>[a-z:_]+)'"

# The queues change Project boards as well as read them, so a token that lost
# Projects needs `project`, which covers both. `read:project` alone leaves every
# change refused. GitHub words that refusal as missing admin rights.
# ASSUMPTION: that wording beside the word Project is always the missing scope,
# because the owner of these boards is the person signed in.
_PROJECT_SCOPE = (
    r"requires one of the following scopes: \['read:project'|"
    r"\bProject\b[^\n]*Must have admin rights to Repository"
)

# Checked in order against a failure's error. The first match names the cause.
# A sentence may name a group of its pattern as \g<name>.
_KNOWN: tuple[tuple[re.Pattern[str], str, bool], ...] = (
    (
        re.compile(_PROJECT_SCOPE),
        "gh's token may not change Project boards. "
        "To allow it, run: gh auth refresh -h github.com -s project",
        False,
    ),
    (
        re.compile(_MISSING_SCOPE),
        r"gh's token lacks the \g<scope> scope. "
        r"To add it, run: gh auth refresh -s \g<scope>",
        False,
    ),
    (re.compile(r"rate limit", re.I), "GitHub's API rate limit ran out", True),
    (
        re.compile(
            r"error connecting to api\.github\.com|githubstatus\.com|"
            + _GITHUB_NETWORK,
            re.I,
        ),
        "GitHub could not be reached",
        True,
    ),
    (
        re.compile(
            r"can't reach the api server|ENOTFOUND|ECONNRESET|ETIMEDOUT|"
            r"provider reported transient|overloaded",
            re.I,
        ),
        "The model API could not be reached",
        True,
    ),
)


def known_cause(error: str) -> Known | None:
    """The known cause that `error` reports, or None when it reports none."""
    for pattern, sentence, transient in _KNOWN:
        match = pattern.search(error)
        if match is not None:
            return Known(match.expand(sentence), transient)
    return None
