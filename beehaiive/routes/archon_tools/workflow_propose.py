"""Asking Claude to change a workflow on the Workflows page.

Claude edits a copy of the draft in a copy of the workflow's pack, and Archon
checks the result. These routes start that work, report how it stands, and
cancel or forget it. None of them writes the workflow's file: you take the
proposal into the editor, and the editor's save writes it.
"""

from __future__ import annotations

from typing import cast

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import Field

from ...archon.cli import ArchonCliError
from ...records import Record
from ...workflows.proposer import CHECK_WAIT, Job, Proposer
from .workflow_edit import Draft, entry_of
from .workflows import WORKFLOW_NAME, CheckBusy, checker, no_such

router = APIRouter()
_NOTHING = "Claude has no proposal for this workflow."


class Ask(Draft):
    # What you want changed, in your own words. It reaches Claude on its
    # standard input, never as an argument.
    instruction: str = Field(min_length=1, max_length=4000)


def proposer_of(request: Request) -> Proposer:
    return cast(Proposer, request.app.state.proposer)


@router.post("/workflows/{name}/proposal", response_model=None)
def ask_claude(request: Request, name: str, ask: Ask) -> Record | JSONResponse:
    """Start Claude on a change to the workflow, from the text you have now."""
    entry = entry_of(request, name)
    if entry is None:
        return no_such()
    instruction = ask.instruction.strip()
    if not instruction:
        return JSONResponse({"error": "Say what Claude should change."}, 422)
    known_as = entry.path.stem
    if not WORKFLOW_NAME.fullmatch(known_as):
        return JSONResponse(
            {"error": f"BeeHAIve cannot ask Archon about a file named {known_as}."},
            status_code=400,
        )
    check = checker(request, wait=CHECK_WAIT)

    def checked(workflow: str, more: list[str]) -> Record:
        try:
            return check(workflow, more)
        except CheckBusy as error:
            raise ArchonCliError("Archon stayed busy with another check.") from error

    proposer = proposer_of(request)
    job = Job(
        workflow=entry.name,
        path=entry.path,
        pack=entry.pack,
        known_as=known_as,
        instruction=instruction,
        content=ask.content,
        check=checked,
    )
    started = proposer.start(job)
    if started is None:
        return JSONResponse(
            {"error": "Claude is already working on a proposal. Wait for it to end."},
            status_code=409,
        )
    return started.record(proposer.now())


@router.get("/workflows/{name}/proposal", response_model=None)
def proposal(request: Request, name: str) -> Record | JSONResponse:
    """How Claude's latest proposal for the workflow stands."""
    proposer = proposer_of(request)
    found = proposer.latest(name) if WORKFLOW_NAME.fullmatch(name) else None
    if found is None:
        return JSONResponse({"error": _NOTHING}, status_code=404)
    return found.record(proposer.now())


@router.delete("/workflows/{name}/proposal", response_model=None)
def drop_proposal(request: Request, name: str) -> Record | JSONResponse:
    """Stop Claude if it is still working, or forget the proposal it made."""
    proposer = proposer_of(request)
    found = proposer.drop(name) if WORKFLOW_NAME.fullmatch(name) else None
    if found is None:
        return JSONResponse({"error": _NOTHING}, status_code=404)
    return found.record(proposer.now())
