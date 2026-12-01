"""What the walk back through one binding's fires has found."""

from __future__ import annotations

from dataclasses import dataclass, field

from .fire import Fire


@dataclass
class Search:
    """What the walk back through one binding's fires found so far."""

    queued: list[Fire] = field(default_factory=list[Fire])
    unread: int = 0
    # Whether every fire that could still hold a queued start was read.
    complete: bool = True
    inspected: int = 0
    # The resources its fires asked for, and those it got a run started on.
    used: set[str] = field(default_factory=set[str])
    proven: set[str] = field(default_factory=set[str])

    def take(self, fire: Fire | None) -> None:
        if fire is None:
            self.unread += 1
            return
        if not fire.request:
            return
        self.used.add(fire.resource)
        if fire.request == "admitted":
            self.proven.add(fire.resource)
        if fire.queued:
            self.queued.append(fire)

    @property
    def proven_all(self) -> bool:
        return bool(self.used) and self.used <= self.proven
