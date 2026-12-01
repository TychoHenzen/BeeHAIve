"""What Disable, Unschedule and Delete share: each stops a binding's Windows
task, then withdraws the starts Archon still has queued for that binding."""

from __future__ import annotations

from fastapi import Request
from fastapi.responses import JSONResponse

from ...archon.scheduler import Scheduler, task_name
from ...archon.stop.bindings import stop_bindings
from ...archon.stop.target import Target
from ...records import Record, as_dict, as_list, get_str
from .common import cli_of, folder_of

# A task that is disabled, or that is not there, no longer fires its binding.
# Any other state, an error, or no report at all means it may still fire, so
# its binding keeps its queued starts, as with a task Unschedule cannot remove.
SWITCHED_OFF = frozenset({"Disabled", "Absent"})


def scheduled(scheduler: Scheduler, name: str) -> bool:
    return scheduler.supported and any(
        task.get("name") == task_name(name) for task in scheduler.list()
    )


def target_of(name: str, summary: Record) -> Target:
    # The ids come from the file, since a hand-written binding need not be
    # named after them. Without a file, the name is what the console writes.
    return Target(
        get_str(summary, "sourceInstanceId") or name,
        get_str(summary, "bindingId") or name,
        folder_of(summary),
    )


def stop_one(request: Request, name: str, summary: Record) -> Record:
    (stop,) = stop_bindings(cli_of(request), [target_of(name, summary)])
    return stop


def not_stopped(stop: Record) -> JSONResponse:
    """Delete's answer when a queued start of the binding is still there."""
    failed = [as_dict(start) for start in as_list(stop.get("failed"))]
    reason = get_str(stop, "error") or (
        f"{len(failed)} queued start(s) of this binding could not be withdrawn."
    )
    return JSONResponse(
        {
            "error": f"{reason} The binding file stays, so Delete can try again.",
            "detail": "\n".join(get_str(start, "error") or "" for start in failed),
            "stop": stop,
        },
        status_code=502,
    )


def withdraw_switched_off(
    request: Request, known: dict[str, Record], rows: list[Record | None]
) -> None:
    """Withdraws the queued starts of each binding whose task is now off, and
    puts what that did on its row as `stop`."""
    off = [
        row
        for row in rows
        if row is not None
        and row.get("state") in SWITCHED_OFF
        and str(row["name"]) in known
    ]
    if not off:
        return
    targets = [target_of(str(row["name"]), known[str(row["name"])]) for row in off]
    for row, stop in zip(off, stop_bindings(cli_of(request), targets), strict=True):
        row["stop"] = stop
