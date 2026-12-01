"""The runs a binding started that are still running or paused."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from ...records import Record, as_dict, as_list, dig, get_str
from ..cli import ArchonCli, ArchonCliError


def live_listing(cli: ArchonCli, cwd: Path | None) -> list[Record] | str:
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


def _run(run: Record, metadata: Record | None) -> Record:
    return {
        "id": get_str(run, "id"),
        "workflow": get_str(run, "workflow_name"),
        "status": get_str(run, "status"),
        # "quota" when Archon parked it at the usage limit, "wait" when it
        # waits for an answer.
        "pauseCause": get_str(metadata, "pause_cause"),
        "startedAt": get_str(run, "started_at"),
    }


def binding_runs(listing: Sequence[Record], binding_id: str) -> list[Record]:
    """The runs in `listing` that this binding's fires started."""
    runs: list[Record] = []
    for run in listing:
        metadata = as_dict(dig(run, "metadata"))
        started = as_dict(dig(metadata, "resource_start"))
        if get_str(started, "bindingId") == binding_id:
            runs.append(_run(run, metadata))
    return runs
