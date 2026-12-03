"""A clock a test sets by hand."""

from __future__ import annotations

from datetime import datetime

from tests.transcripts import at


class Clock:
    def __init__(self, seconds: float) -> None:
        self.now = at(seconds)

    def __call__(self) -> datetime:
        return self.now
