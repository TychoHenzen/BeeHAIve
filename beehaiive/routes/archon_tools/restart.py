"""A safe restart: pause the tasks, wait until no run is left, restart, resume.

The console reads the runs from Archon's API and checks each one's
metadata.execution_owner against the processes listed here.
"""

from __future__ import annotations

import socket

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ...archon.cli import ArchonCliError
from ...archon.pause import NOT_PAUSED
from ...archon.pause_unreadable import PauseUnreadable
from ...archon.pausing import pause_triggers, resume_triggers
from .common import (
    failed,
    pause_of,
    record_failed,
    record_unreadable,
    scheduler_of,
    store_of,
)

router = APIRouter()


@router.get("/triggers/pause")
def pause_status(request: Request) -> dict[str, object]:
    """Whether triggers are paused, and which bindings Resume turns back on.
    Only reads BeeHAIve's own file, so every page can ask."""
    pause = pause_of(request).read()
    return pause.as_record() if pause else dict(NOT_PAUSED)


@router.post("/triggers/pause", response_model=None)
def pause(request: Request) -> dict[str, object] | JSONResponse:
    try:
        return pause_triggers(
            pause_of(request), scheduler_of(request), store_of(request)
        )
    except PauseUnreadable as error:
        return record_unreadable(error)
    except ArchonCliError as error:
        return failed(error)
    except OSError:
        return record_failed()


@router.post("/triggers/resume", response_model=None)
def resume(request: Request) -> dict[str, object] | JSONResponse:
    try:
        return resume_triggers(
            pause_of(request), scheduler_of(request), store_of(request)
        )
    except PauseUnreadable as error:
        return record_unreadable(error)
    except ArchonCliError as error:
        return failed(error)
    except OSError:
        return record_failed()


@router.get("/triggers/processes", response_model=None)
def archon_processes(request: Request) -> dict[str, object] | JSONResponse:
    # Archon records the host by its name, so only owners on this host can be checked.
    scheduler, host = scheduler_of(request), socket.gethostname()
    if not scheduler.supported:
        return {"supported": False, "host": host, "pids": []}
    try:
        return {"supported": True, "host": host, "pids": scheduler.archon_processes()}
    except ArchonCliError as error:
        return failed(error)
