"""What every Archon tools route reads from the app, and how a failure reads."""

from __future__ import annotations

from typing import cast

from fastapi import Request
from fastapi.responses import JSONResponse

from ...archon.cli import ArchonCli, ArchonCliError
from ...archon.pipeline import PipelineReader
from ...archon.receipts import ReceiptReader
from ...archon.scheduler import Scheduler
from ...archon.settings import ArchonSettings
from ...archon.triggers import BindingError, TriggerStore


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


def failed(
    error: BindingError | ArchonCliError | KeyError, status: int = 502
) -> JSONResponse:
    # A reply carries only BeeHAIve's own sentences and what a command printed,
    # never the text of an exception from Python or a library.
    missing = isinstance(error, KeyError)
    message = "No such binding." if missing else error.message
    detail = error.detail if isinstance(error, ArchonCliError) else ""
    body = {"error": message, "detail": detail}
    return JSONResponse(body, status_code=status)
