"""A trigger pause for a safe restart: the bindings it turned off.

Pause disables every Archon- task that is on and writes down which ones it
turned off. Resume turns on only those, so a binding someone had disabled on
its own stays off. PauseRecord keeps the list in BeeHAIve's own file, and
pausing.py switches the tasks.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from ..records import Record

NOT_PAUSED: Record = {"paused": False, "names": [], "since": None}


@dataclass(frozen=True)
class Pause:
    """The bindings whose tasks Pause turned off and Resume will turn on."""

    names: tuple[str, ...]
    since: str | None

    def as_record(self) -> Record:
        return {"paused": True, "names": list(self.names), "since": self.since}

    def shown(self) -> Record:
        """What the console shows once this pause is written. A pause of no
        binding removes the record, so triggers are then not paused."""
        if not self.names:
            return dict(NOT_PAUSED)
        return self.as_record()

    def adding(self, names: Iterable[str]) -> Pause:
        return Pause(tuple(dict.fromkeys([*self.names, *names])), self.since)

    def without(self, names: Iterable[str]) -> Pause:
        dropped = set(names)
        kept = (name for name in self.names if name not in dropped)
        return Pause(tuple(kept), self.since)
