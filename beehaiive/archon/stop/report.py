"""What stopping one binding found: the starts it withdrew or could not, and
the runs it left going."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from ...records import Record
from ..receipts import LIST_LIMIT
from .fire import Fire
from .runs import binding_runs
from .search import Search


def _start(fire: Fire, **extra: object) -> Record:
    return {
        "requestId": fire.request_id,
        "receiptId": fire.receipt_id,
        "receivedAt": fire.received_at,
        **extra,
    }


def _incomplete(search: Search) -> str:
    if search.inspected:
        return (
            f"BeeHAIve read this binding's {search.inspected} newest fires and "
            "none of them started a run, so it stopped there. A start queued "
            "before them may still be waiting."
        )
    return (
        f"None of Archon's newest {LIST_LIMIT} receipts is from this binding, "
        "so a start it queued before them was not looked for."
    )


def search_warnings(search: Search) -> list[str]:
    warnings: list[str] = []
    if search.unread:
        warnings.append(
            f"{search.unread} of this binding's fires could not be read from "
            "Archon, so a start one of them queued may still be waiting."
        )
    if not search.complete:
        warnings.append(_incomplete(search))
    return warnings


@dataclass
class Report:
    withdrawn: list[Record] = field(default_factory=list[Record])
    moved: list[Record] = field(default_factory=list[Record])
    failed: list[Record] = field(default_factory=list[Record])
    warnings: list[str] = field(default_factory=list[str])
    error: str | None = None
    # None, not an empty list, when Archon could not say.
    live: list[Record] | None = None

    def add(self, fire: Fire, outcome: str, said: str) -> None:
        """Note what `withdraw` did with `fire`."""
        if outcome == "withdrawn":
            self.withdrawn.append(_start(fire))
            return
        if outcome == "moved":
            self.moved.append(_start(fire, status=said))
            return
        self.failed.append(_start(fire, error=said))

    def take_live(self, listing: Sequence[Record] | str, binding_id: str) -> None:
        if isinstance(listing, str):
            self.warnings.append(
                f"BeeHAIve could not list this binding's live runs: {listing}"
            )
            return
        self.live = binding_runs(listing, binding_id)

    def record(self) -> Record:
        return {
            "stopped": self.error is None and not self.failed,
            "withdrawn": self.withdrawn,
            "moved": self.moved,
            "failed": self.failed,
            "live": self.live,
            "error": self.error,
            "warnings": self.warnings,
        }
