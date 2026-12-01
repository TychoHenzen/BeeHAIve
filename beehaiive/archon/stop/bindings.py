"""Stop bindings: withdraw every start they still have queued, then list the
runs they left going."""

from __future__ import annotations

from collections.abc import Sequence

from ...records import Record
from ..cli import ArchonCli, ArchonCliError
from .queued import find_queued, receipt_rows
from .report import Report, search_warnings
from .runs import live_listing
from .target import Target
from .withdraw import withdraw


def _withdraw_queued(cli: ArchonCli, rows: Sequence[Record], target: Target) -> Report:
    search = find_queued(cli, rows, target)
    report = Report(warnings=search_warnings(search))
    for fire in search.queued:
        report.add(fire, *withdraw(cli, fire))
    return report


def _withdraw_all(cli: ArchonCli, targets: Sequence[Target]) -> list[Report]:
    try:
        rows = receipt_rows(cli)
    except ArchonCliError as problem:
        error = (
            "BeeHAIve could not read this binding's fires from Archon, so it "
            f"withdrew nothing: {problem.message}"
        )
        return [Report(error=error) for _ in targets]
    return [_withdraw_queued(cli, rows, target) for target in targets]


def stop_bindings(cli: ArchonCli, targets: Sequence[Target]) -> list[Record]:
    """Withdraw every start each binding still has queued, then list its live
    runs. `error` means Archon's receipts could not be listed, and `failed`
    holds the starts still queued; either leaves `stopped` false. Disable all
    lists the receipts once for every binding, and the live runs once per folder.
    """
    reports = _withdraw_all(cli, targets)
    # Listed after every withdrawal, so a start admitted meanwhile shows here.
    folders = dict.fromkeys(target.cwd for target in targets)
    listings = {cwd: live_listing(cli, cwd) for cwd in folders}
    for target, report in zip(targets, reports, strict=True):
        report.take_live(listings[target.cwd], target.binding_id)
    return [report.record() for report in reports]
