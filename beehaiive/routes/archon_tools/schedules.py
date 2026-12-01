"""Listing, installing, switching and removing the Windows tasks of bindings."""

from __future__ import annotations

from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ...archon.cli import ArchonCliError
from ...archon.scheduler import TaskSwitch
from ...archon.triggers import BindingError, check_name
from ...records import Record
from .common import (
    failed,
    pause_of,
    record_failed,
    scheduler_of,
    store_of,
    while_paused,
)
from .stopping import scheduled, stop_one, withdraw_switched_off

router = APIRouter()


MAX_SWITCH = 500


class ScheduleSwitch(BaseModel):
    """Bindings whose Windows tasks go on or off together."""

    names: list[str] = Field(max_length=MAX_SWITCH)
    enabled: bool


def _switch_for(
    summary: Record | None, enabled: bool, config: Path
) -> TaskSwitch | str:
    """The task switch for one binding, or why it cannot be switched."""
    if summary is None:
        return "No such binding."
    name, cwd = str(summary["name"]), summary["cwd"]
    interval = summary["intervalSeconds"]
    if not enabled:
        return TaskSwitch(name, False, config)
    if not isinstance(cwd, str) or not isinstance(interval, int):
        return "The binding needs launch.cwd and schedule.intervalSeconds."
    return TaskSwitch(name, True, config, cwd, interval)


@router.get("/triggers/schedules", response_model=None)
def schedules(request: Request) -> dict[str, object] | JSONResponse:
    scheduler = scheduler_of(request)
    if not scheduler.supported:
        return {"supported": False, "tasks": []}
    try:
        return {"supported": True, "tasks": scheduler.list()}
    except ArchonCliError as error:
        return failed(error)


@router.put("/triggers/schedules", response_model=None)
def switch_schedules(
    form: ScheduleSwitch, request: Request
) -> dict[str, object] | JSONResponse:
    """Turn many bindings' tasks on or off in one Task Scheduler call.

    On resumes a disabled task and creates a missing one; off disables the
    task and keeps it, with its cadence and last run, then withdraws the
    starts Archon still has queued for it, as Unschedule does. Only bindings
    that exist are touched, so the browser cannot reach any other Archon- task.
    While triggers are paused only off is allowed, and it also takes the
    bindings out of the pause, so Resume leaves them off.
    """
    store = store_of(request)
    try:
        names = list(dict.fromkeys(check_name(name) for name in form.names))
    except BindingError as error:
        return failed(error, 400)
    if form.enabled and (paused := while_paused(request)) is not None:
        return paused
    known = {str(summary["name"]): summary for summary in store.summaries()}
    outcomes: dict[str, Record] = {}
    switches: list[TaskSwitch] = []
    for name in names:
        switch = _switch_for(known.get(name), form.enabled, store.path_for(name))
        if isinstance(switch, str):
            outcomes[name] = {"name": name, "error": switch}
        else:
            switches.append(switch)
    if switches:
        try:
            for row in scheduler_of(request).switch(switches):
                outcomes[str(row["name"])] = row
        except ArchonCliError as error:
            return failed(error)
    if not form.enabled:
        withdraw_switched_off(request, known, [outcomes.get(name) for name in names])
    silent: Record = {"error": "Task Scheduler did not report on this binding."}
    results = [outcomes.get(name, {"name": name} | silent) for name in names]
    if not form.enabled:
        try:
            pause_of(request).forget(
                str(row["name"]) for row in results if "error" not in row
            )
        except OSError:
            return record_failed()
    return {"results": results}


@router.put("/triggers/bindings/{name}/schedule", response_model=None)
def install_schedule(name: str, request: Request) -> dict[str, object] | JSONResponse:
    try:
        summary = store_of(request).summary(name)
    except (BindingError, KeyError) as error:
        return failed(error, 404)
    interval, cwd = summary["intervalSeconds"], summary["cwd"]
    if not isinstance(interval, int) or not isinstance(cwd, str):
        return JSONResponse(
            {"error": "The binding needs launch.cwd and schedule.intervalSeconds."},
            status_code=400,
        )
    # A new task starts on, so while paused it would fire behind the pause.
    if (paused := while_paused(request)) is not None:
        return paused
    try:
        scheduler_of(request).install(
            name, store_of(request).existing(name), cwd, interval
        )
    except ArchonCliError as error:
        return failed(error)
    return {"installed": True}


@router.delete("/triggers/bindings/{name}/schedule", response_model=None)
def remove_schedule(name: str, request: Request) -> dict[str, object] | JSONResponse:
    """Stop a binding: its Windows task, then the starts Archon queued for it.

    Removing the task stops only this binding's own fires. A start it already
    queued would still run, since any other binding's fire drains the whole
    host. A task already gone goes straight to the withdrawal, so trying again
    after a failed one is safe. A task that will not go stops here with
    nothing withdrawn: the binding still fires, so it is not stopped.
    """
    scheduler = scheduler_of(request)
    try:
        check_name(name)
        removed = scheduled(scheduler, name)
        if removed:
            scheduler.remove(name)
    except BindingError as error:
        return failed(error, 404)
    except ArchonCliError as error:
        return failed(error)
    try:
        summary = store_of(request).summary(name)
    except KeyError:
        summary = {}
    return {"removed": removed, "stop": stop_one(request, name, summary)}
