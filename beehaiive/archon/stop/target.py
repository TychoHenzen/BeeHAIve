"""Which binding a stop is for."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Target:
    """A binding to stop: the ids its fires carry, and the folder its runs are
    listed from."""

    source_id: str
    binding_id: str
    cwd: Path | None
