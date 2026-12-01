"""Where Claude Code keeps its configuration folder and state file."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path


def default_claude_home() -> Path:
    return Path.home() / ".claude"


@dataclass(frozen=True)
class ClaudeSettings:
    """Claude Code's configuration folder and the state file that goes with it."""

    home: Path
    state_file: Path

    @classmethod
    def from_values(cls, values: Mapping[str, str]) -> ClaudeSettings:
        raw = values.get("BEEHAIIVE_CLAUDE_HOME", "").strip()
        raw = raw or values.get("CLAUDE_CONFIG_DIR", "").strip()
        if not raw:
            return cls(default_claude_home(), Path.home() / ".claude.json")
        # A relocated configuration folder keeps .claude.json inside itself.
        home = Path(raw).expanduser()
        return cls(home, home / ".claude.json")
