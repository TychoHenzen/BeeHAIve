"""Stop a trigger binding: withdraw the starts it queued, and say what still runs.

Removing a binding's Windows task stops its own fires, but not what Archon
already queued for it. A binding with overlap "queue" leaves one start request
per fire while its resource is full, and `archon trigger fire` from any other
binding drains the whole host, so those requests keep starting runs after the
trigger looks off. On 2026-11-26 four CardCleaner refine runs started that way
after the refine trigger was unscheduled.

`queued.py` finds those starts. A run a binding started keeps going until it
ends or is cancelled, and one parked at the provider's usage limit continues by
itself when the limit resets, so its live runs are listed for the person to
decide on.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from pathlib import Path

from ..records import Record, as_dict, as_list, dig, get_str
from .cli import ARCHON_ID, ArchonCli, ArchonCliError
from .queued import Fire, Search, find_queued, receipt_rows
from .receipts import LIST_LIMIT


@dataclass(frozen=True)
class Target:
    """A binding to stop: the ids its fires carry, and the folder its runs are
    listed from."""

    source_id: str
    binding_id: str
    cwd: Path | None


def _request_status(cli: ArchonCli, request_id: str) -> str | None:
    try:
        return get_str(as_dict(cli.json(["trigger", "inspect", request_id])), "status")
    except ArchonCliError:
        return None


def withdraw(cli: ArchonCli, fire: Fire) -> tuple[str, str]:
    """Withdraw one queued start: ("withdrawn", ""), ("moved", its status now)
    when it left the queue first, or ("failed", why)."""
    if not ARCHON_ID.fullmatch(fire.request_id):
        return "failed", "Archon did not give this queued start a request id."
    try:
        cli.json(["trigger", "withdraw", fire.request_id])
    except ArchonCliError as error:
        # Another binding's fire drains the host and may admit it first;
        # Archon then refuses, since only untouched queued work can go.
        status = _request_status(cli, fire.request_id)
        if status is not None and status != "queued":
            return "moved", status
        return "failed", error.message
    return "withdrawn", ""


def _live_listing(cli: ArchonCli, cwd: Path | None) -> list[Record] | str:
    """The running and paused runs `workflow status` lists in `cwd`, or why
    Archon could not list them.

    `workflow status` lists only those two, and it needs a git checkout as
    its folder even with --all, so it runs in the binding's own folder.
    A run Archon admitted seconds ago is still pending and not listed yet.
    """
    try:
        loaded = cli.json(["workflow", "status", "--all"], cwd)
    except ArchonCliError as problem:
        return problem.message
    return [
        run for run in map(as_dict, as_list(dig(loaded, "runs"))) if run is not None
    ]


def _binding_runs(listing: Sequence[Record], binding_id: str) -> list[Record]:
    runs: list[Record] = []
    for run in listing:
        metadata = as_dict(dig(run, "metadata"))
        if get_str(as_dict(dig(metadata, "resource_start")), "bindingId") != binding_id:
            continue
        runs.append(
            {
                "id": get_str(run, "id"),
                "workflow": get_str(run, "workflow_name"),
                "status": get_str(run, "status"),
                # "quota" when Archon parked it at the usage limit, "wait"
                # when it waits for an answer.
                "pauseCause": get_str(metadata, "pause_cause"),
                "startedAt": get_str(run, "started_at"),
            }
        )
    return runs


def _start(fire: Fire, **extra: object) -> Record:
    return {
        "requestId": fire.request_id,
        "receiptId": fire.receipt_id,
        "receivedAt": fire.received_at,
        **extra,
    }


def _search_warnings(search: Search) -> Sequence[str]:
    warnings: list[str] = []
    if search.unread:
        warnings.append(
            f"{search.unread} of this binding's fires could not be read from "
            "Archon, so a start one of them queued may still be waiting."
        )
    if not search.complete and search.inspected:
        warnings.append(
            f"BeeHAIve read this binding's {search.inspected} newest fires and "
            "none of them started a run, so it stopped there. A start queued "
            "before them may still be waiting."
        )
    elif not search.complete:
        warnings.append(
            f"None of Archon's newest {LIST_LIMIT} receipts is from this binding, "
            "so a start it queued before them was not looked for."
        )
    return warnings


@dataclass
class _Report:
    withdrawn: list[Record] = field(default_factory=list[Record])
    moved: list[Record] = field(default_factory=list[Record])
    failed: list[Record] = field(default_factory=list[Record])
    warnings: list[str] = field(default_factory=list[str])
    error: str | None = None
    # None, not an empty list, when Archon could not say.
    live: list[Record] | None = None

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


def _withdraw_queued(cli: ArchonCli, rows: Sequence[Record], target: Target) -> _Report:
    report = _Report()
    search = find_queued(cli, rows, target.source_id, target.binding_id)
    report.warnings.extend(_search_warnings(search))
    for fire in search.queued:
        outcome, said = withdraw(cli, fire)
        if outcome == "withdrawn":
            report.withdrawn.append(_start(fire))
        elif outcome == "moved":
            report.moved.append(_start(fire, status=said))
        else:
            report.failed.append(_start(fire, error=said))
    return report


def stop_bindings(cli: ArchonCli, targets: Sequence[Target]) -> list[Record]:
    """For each binding in turn, withdraw every start it still has queued, then
    list its live runs.

    `error` is set when Archon's receipts could not be listed at all, and
    `failed` holds the starts that are still queued. Either means the binding
    is not stopped yet; `stopped` says whether it is. Disable all can stop
    every binding at once, so the receipts are listed once for all of them,
    and the live runs once per folder.
    """
    try:
        rows = receipt_rows(cli)
    except ArchonCliError as problem:
        error = (
            "BeeHAIve could not read this binding's fires from Archon, so it "
            f"withdrew nothing: {problem.message}"
        )
        reports = [_Report(error=error) for _ in targets]
    else:
        reports = [_withdraw_queued(cli, rows, target) for target in targets]
    # Listed after every withdrawal, so a start admitted meanwhile shows here.
    listings: dict[Path | None, list[Record] | str] = {}
    for target, report in zip(targets, reports, strict=True):
        if target.cwd not in listings:
            listings[target.cwd] = _live_listing(cli, target.cwd)
        listing = listings[target.cwd]
        if isinstance(listing, str):
            report.warnings.append(
                f"BeeHAIve could not list this binding's live runs: {listing}"
            )
        else:
            report.live = _binding_runs(listing, target.binding_id)
    return [report.record() for report in reports]
