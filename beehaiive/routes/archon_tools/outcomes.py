"""What each run did: real work, an idle check, or a failure and its cause."""

from __future__ import annotations

from typing import cast

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ...archon.cli import ARCHON_ID
from ...archon.outcome_reader import OutcomeReader

router = APIRouter()
MOST_IDS = 200


def outcomes_of(request: Request) -> OutcomeReader:
    return cast(OutcomeReader, request.app.state.outcomes)


@router.get("/runs/outcomes", response_model=None)
async def run_outcomes(
    request: Request, ids: str = ""
) -> dict[str, object] | JSONResponse:
    """The outcome of each run in `ids`, a comma-separated list."""
    wanted = [part for part in (p.strip() for p in ids.split(",")) if part]
    if len(wanted) > MOST_IDS:
        return JSONResponse(
            {"error": f"Ask for at most {MOST_IDS} runs at a time."}, status_code=400
        )
    # Each id becomes part of a request path to Archon, so only an id will do.
    if not all(ARCHON_ID.fullmatch(run_id) for run_id in wanted):
        return JSONResponse({"error": "That is not a run id."}, status_code=400)
    return {"outcomes": await outcomes_of(request).outcomes(wanted)}
