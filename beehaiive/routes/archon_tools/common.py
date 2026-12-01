"""What every Archon tools route reads from the app, and how a failure reads."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import cast

from fastapi import Request
from fastapi.responses import JSONResponse

from ...archon.cli import ArchonCli, ArchonCliError
from ...archon.pause_record import PauseRecord
from ...archon.pause_unreadable import PauseUnreadable
from ...archon.pipeline import PipelineReader
from ...archon.receipts import ReceiptReader
from ...archon.scheduler import Scheduler
from ...archon.settings import ArchonSettings
from ...archon.triggers import BindingError, TriggerStore
from ...records import Record

logger = logging.getLogger(__name__)


def settings_of(request: Request) -> ArchonSettings:
    return cast(ArchonSettings, request.app.state.archon_settings)


def cli_of(request: Request) -> ArchonCli:
    return cast(ArchonCli, request.app.state.archon_cli)


def store_of(request: Request) -> TriggerStore:
    return cast(TriggerStore, request.app.state.trigger_store)


def scheduler_of(request: Request) -> Scheduler:
    return cast(Scheduler, request.app.state.scheduler)


def pipeline_of(request: Request) -> PipelineReader:
    return cast(PipelineReader, request.app.state.pipeline)


def receipts_of(request: Request) -> ReceiptReader:
    return cast(ReceiptReader, request.app.state.receipts)


def pause_of(request: Request) -> PauseRecord:
    return cast(PauseRecord, request.app.state.pause_record)


def while_paused(request: Request) -> JSONResponse | None:
    """A refusal for anything that would start a run or switch a task on
    while triggers are paused for a restart."""
    if pause_of(request).read() is None:
        return None
    return JSONResponse(
        {
            "error": "Triggers are paused for a restart. Resume them first.",
            "detail": "",
        },
        status_code=409,
    )


def record_failed() -> JSONResponse:
    logger.exception("The trigger pause record could not be written.")
    return JSONResponse(
        {"error": "The pause record could not be written. BeeHAIve's log has why."},
        status_code=500,
    )


def record_unreadable(error: PauseUnreadable) -> JSONResponse:
    """Pause and Resume left a record they cannot read alone. The reply names
    the file; the log keeps why it could not be read."""
    logger.warning("The trigger pause record cannot be read.", exc_info=error)
    return failed(error, status=409)


def folder_of(summary: Record) -> Path | None:
    """The binding's folder, where its fires and `workflow status` run."""
    cwd = summary.get("cwd")
    return Path(cwd) if isinstance(cwd, str) and Path(cwd).is_dir() else None


def failed(
    error: BindingError | ArchonCliError | PauseUnreadable | KeyError,
    status: int = 502,
) -> JSONResponse:
    # A reply carries only BeeHAIve's own sentences and what a command printed,
    # never the text of an exception from Python or a library.
    missing = isinstance(error, KeyError)
    message = "No such binding." if missing else error.message
    detail = error.detail if isinstance(error, ArchonCliError) else ""
    body = {"error": message, "detail": detail}
    return JSONResponse(body, status_code=status)
