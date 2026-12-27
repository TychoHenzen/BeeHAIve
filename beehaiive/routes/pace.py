"""Status for the sidebar's Claude Code and Codex pace gates."""

from __future__ import annotations

from typing import cast

from fastapi import APIRouter, Request

from ..pace import PaceMonitor
from ..records import Record

router = APIRouter()


@router.get("/api/pace")
def pace(request: Request) -> Record:
    return cast(PaceMonitor, request.app.state.pace).read()
