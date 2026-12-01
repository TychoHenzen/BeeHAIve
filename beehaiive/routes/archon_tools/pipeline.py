"""The Pipeline page: the repositories a pbi queue serves and their ledger."""

from __future__ import annotations

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from ...archon.cli import ArchonCliError
from ...archon.pipeline import pipelines
from .common import failed, pipeline_of, store_of

router = APIRouter()


class PipelineRead(BaseModel):
    repository: str


@router.get("/pipeline", response_model=None)
def pipeline(
    request: Request, repository: str | None = None
) -> dict[str, object] | JSONResponse:
    """The repositories a pbi queue serves, and the kept reading of one of them.

    A reading takes a GitHub snapshot and most of a minute, so a GET only
    returns what was read in the last five minutes; the POST below reads.
    """
    served = pipelines(store_of(request).summaries())
    if repository is not None and repository not in served:
        return JSONResponse(
            {"error": "No pbi queue binding serves that repository."}, status_code=404
        )
    kept = pipeline_of(request).kept(repository) if repository else None
    return {"repositories": sorted(served), "ledger": kept}


@router.post("/pipeline", response_model=None)
def read_pipeline(
    form: PipelineRead, request: Request
) -> dict[str, object] | JSONResponse:
    # The repository becomes a CLI argument, so only one a binding names will do.
    cwd = pipelines(store_of(request).summaries()).get(form.repository)
    if cwd is None:
        return JSONResponse(
            {"error": "No pbi queue binding serves that repository."}, status_code=404
        )
    try:
        return {"ledger": pipeline_of(request).read(form.repository, cwd)}
    except ArchonCliError as error:
        return failed(error)
