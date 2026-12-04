"""The side bar's pace monitor: how the weekly pace gate holds Claude Code now.

The gate is the `pace_gate.py` hook in Claude Code's folder. After each tool
batch it holds the session while weekly usage runs ahead of an even curve.
BeeHAIve only reads it: the hook's own status and its log of holds.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from ..archon.cli import Runner, run_process
from ..records import Record
from .gate import GateReader
from .holds import log_lines, recent_holds

LOG = ("hook-state", "pace-gate.log")


def utc_now() -> datetime:
    return datetime.now(UTC)


class PaceMonitor:
    def __init__(
        self,
        claude_home: Path,
        runner: Runner = run_process,
        python: str | None = None,
        clock: Callable[[], datetime] = utc_now,
    ) -> None:
        self.gate = GateReader(claude_home, runner, python)
        self.log = claude_home.joinpath(*LOG)
        self._clock = clock

    def read(self) -> Record:
        """{"gate": what the hook says now, "recent": the holds of the last
        half hour and how much they slowed the work between them}."""
        recent = recent_holds(log_lines(self.log), self._clock())
        return {"gate": self.gate.read(), "recent": recent.record()}
