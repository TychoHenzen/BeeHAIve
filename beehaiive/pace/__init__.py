"""Read Claude Code and Codex pace status and Claude's log of holds."""

from __future__ import annotations

import os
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
        *,
        codex_home: Path | None = None,
    ) -> None:
        self.gate = GateReader(claude_home, runner, python)
        codex_home = codex_home or Path(
            os.environ.get("CODEX_HOME") or Path.home() / ".codex"
        )
        self.codex = GateReader(codex_home, runner, python, codex=True)
        self.log = claude_home.joinpath(*LOG)
        self._clock = clock

    def read(self) -> Record:
        recent = recent_holds(log_lines(self.log), self._clock())
        return {
            "gate": self.gate.read(),
            "recent": recent.record(),
            "codex": {"gate": self.codex.read()},
        }
