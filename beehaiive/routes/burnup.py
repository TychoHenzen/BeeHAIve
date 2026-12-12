"""The Burn-up page's reading of each project's issues."""

from __future__ import annotations

from typing import cast

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ..archon.cli import ArchonCliError
from ..burnup import BurnupReader
from ..records import Record
from .archon_tools.common import failed

router = APIRouter()


@router.get("/api/burnup", response_model=None)
def burnup(request: Request) -> Record | JSONResponse:
    try:
        return cast(BurnupReader, request.app.state.burnup).read()
    except ArchonCliError as error:
        return failed(error)
