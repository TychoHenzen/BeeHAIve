"""A stand-in for Archon's trigger queue: the receipts it keeps and the start
requests it queues, admits and withdraws between commands."""

from __future__ import annotations

import json
from dataclasses import dataclass, field

from beehaiive.archon.cli import CliResult
from tests.archon_fakes import printed


def refused(error: str) -> CliResult:
    """A refusal as Archon prints it in --json mode."""
    return CliResult(1, json.dumps({"ok": False, "error": error}), "")


@dataclass
class QueueFire:
    """One fire Archon received: its receipt, and the start request it made."""

    receipt_id: str
    source: str
    received_at: str
    resource: str
    # The request's id, or None when Archon refused the fire and made none.
    request_id: str | None


@dataclass
class TriggerQueue:
    """Archon's trigger receipts and start requests, kept between commands.

    It answers `trigger list`, `trigger inspect`, `trigger withdraw` and
    `workflow status` the way Archon 0.14 does in --json mode. A receipt shows
    its request's current status, as Archon's does, so a withdrawn start reads
    as withdrawn on the next inspect.
    """

    fires: list[QueueFire] = field(default_factory=list[QueueFire])
    requests: dict[str, str] = field(default_factory=dict[str, str])
    runs: list[dict[str, object]] = field(default_factory=list[dict[str, object]])
    # Requests another binding's fire admits just before a withdraw reaches them.
    drained: set[str] = field(default_factory=set[str])
    # Requests whose withdraw Archon refuses while they stay queued.
    stuck: set[str] = field(default_factory=set[str])

    def add(
        self,
        source: str,
        request: str | None,
        resource: str = "pbi:github.com/o/repo:refine",
        request_id: str | None = None,
    ) -> QueueFire:
        """Add a fire older than every fire so far. `request` is the status of
        the start it made, or None for a fire Archon refused."""
        number = len(self.fires)
        hour, minute = 12 - number // 60, 59 - number % 60
        made = QueueFire(
            receipt_id=f"rcpt-{number:04d}",
            source=source,
            received_at=f"2026-11-26T{hour:02d}:{minute:02d}:00Z",
            resource=resource,
            request_id=None if request is None else request_id or f"req-{number:04d}",
        )
        if made.request_id is not None and request is not None:
            self.requests[made.request_id] = request
        self.fires.append(made)
        return made

    def statuses(self, source: str) -> list[str]:
        return [
            self.requests[fire.request_id]
            for fire in self.fires
            if fire.source == source and fire.request_id is not None
        ]

    def _disposition(self, request_id: str | None) -> dict[str, object] | None:
        status = self.requests.get(request_id or "")
        if request_id is None or status is None or status == "withdrawn":
            return None
        if status == "admitted":
            return {"status": status, "requestId": request_id, "runId": request_id}
        blocker = {"kind": "run", "id": "run-live"}
        return {"status": status, "requestId": request_id, "blocker": blocker}

    def _receipt(self, fire: QueueFire) -> dict[str, object]:
        entry = {
            "receiptId": fire.receipt_id,
            "bindingId": fire.source,
            "status": "complete" if fire.request_id else "rejected",
            "error": None if fire.request_id else "resource_capacity_conflict",
            "intent": {"resource": fire.resource, "capacity": 1, "overlap": "queue"},
            "requestStatus": self.requests.get(fire.request_id or ""),
            "disposition": self._disposition(fire.request_id),
        }
        return {
            "id": fire.receipt_id,
            "sourceInstanceId": fire.source,
            "receivedAt": fire.received_at,
            "outcome": "matched",
            "bindings": [entry],
        }

    def _inspect(self, wanted: str) -> CliResult:
        for fire in self.fires:
            if fire.receipt_id == wanted:
                return printed(self._receipt(fire))
        if wanted in self.requests:
            return printed({"id": wanted, "status": self.requests[wanted]})
        return refused("Trigger receipt or request not found.")

    def _withdraw(self, request_id: str) -> CliResult:
        if request_id in self.drained:
            self.requests[request_id] = "admitted"
        if self.requests.get(request_id) != "queued" or request_id in self.stuck:
            return refused("Only untouched queued requests can be withdrawn.")
        self.requests[request_id] = "withdrawn"
        return printed({"requestId": request_id, "withdrawn": True})

    def answer(self, command: list[str]) -> CliResult | None:
        verb = command[1:3]
        if verb == ["trigger", "list"]:
            rows = [
                {
                    "id": fire.receipt_id,
                    "sourceInstanceId": fire.source,
                    "outcome": "matched",
                    "receivedAt": fire.received_at,
                }
                for fire in self.fires
            ]
            return printed(rows)
        if verb == ["trigger", "inspect"]:
            return self._inspect(command[3])
        if verb == ["trigger", "withdraw"]:
            return self._withdraw(command[3])
        if verb == ["workflow", "status"]:
            return printed({"runs": self.runs, "scopeFallback": False})
        return None
