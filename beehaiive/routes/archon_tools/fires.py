"""Firing a binding, how its fires went, and the Archon install it uses."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ...archon.cli import ArchonCliError
from ...archon.receipts import RECEIPT_ID, binding_health
from ...archon.triggers import BindingError
from .common import (
    cli_of,
    failed,
    receipts_of,
    settings_of,
    store_of,
    while_paused,
)

router = APIRouter()


FIRE_TIMEOUT = 300.0


@router.get("/settings")
def settings(request: Request) -> dict[str, object]:
    archon = settings_of(request)
    return {
        "url": archon.url,
        "home": str(archon.home),
        "binary": str(archon.binary),
        "defaultHome": archon.is_default_home,
    }


@router.get("/identity", response_model=None)
def identity(request: Request) -> dict[str, object] | JSONResponse:
    try:
        return {"identity": cli_of(request).json(["trigger", "whoami"])}
    except ArchonCliError as error:
        return failed(error)


@router.get("/triggers/health", response_model=None)
def health(request: Request) -> dict[str, object] | JSONResponse:
    """How each binding's newest fire went. `archon trigger list` says
    "matched" for a fire Archon then refused, so only its receipt shows it."""
    try:
        return {
            "bindings": binding_health(
                receipts_of(request), store_of(request).summaries()
            )
        }
    except ArchonCliError as error:
        return failed(error)


@router.post("/triggers/bindings/{name}/fire", response_model=None)
def fire(name: str, request: Request) -> dict[str, object] | JSONResponse:
    if (paused := while_paused(request)) is not None:
        return paused
    try:
        path = store_of(request).existing(name)
        # Run where the scheduled task runs: the binding's own folder.
        cwd = store_of(request).summary(name)["cwd"]
        folder = Path(cwd) if isinstance(cwd, str) and Path(cwd).is_dir() else None
        result = cli_of(request).run(
            ["trigger", "fire", "--config", str(path)],
            cwd=folder,
            timeout=FIRE_TIMEOUT,
        )
    except (BindingError, KeyError) as error:
        return failed(error, 404)
    except ArchonCliError as error:
        return failed(error)
    return {"ok": result.ok, "code": result.code, "output": result.output}


@router.get("/triggers/receipts", response_model=None)
def receipts(request: Request, limit: int = 50) -> dict[str, object] | JSONResponse:
    limit = max(1, min(limit, 1000))
    try:
        return {
            "receipts": cli_of(request).json(["trigger", "list", "--limit", str(limit)])
        }
    except ArchonCliError as error:
        return failed(error)


@router.get("/triggers/receipts/{receipt_id}", response_model=None)
def receipt(receipt_id: str, request: Request) -> dict[str, object] | JSONResponse:
    # The id becomes a CLI argument, so it may not look like an option.
    if not RECEIPT_ID.fullmatch(receipt_id):
        return JSONResponse({"error": "That is not a receipt id."}, status_code=400)
    try:
        result = cli_of(request).run(["trigger", "inspect", receipt_id])
    except ArchonCliError as error:
        return failed(error)
    try:
        return {"ok": result.ok, "receipt": json.loads(result.stdout)}
    except ValueError:
        return {"ok": result.ok, "text": result.output}
