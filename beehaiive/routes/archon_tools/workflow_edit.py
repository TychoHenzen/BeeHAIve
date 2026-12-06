"""Editing a workflow on the Workflows page: the map of a draft for the live
preview, Archon's check of a draft, and the save.

Archon checks a draft in a throwaway copy of the workflow's pack, so it reads
the draft beside the pack's commands, scripts and includes while the live file
stays as it is. A save goes through the Config page's store, which refuses it
when the file changed since the editor loaded it, and only after Archon loads
the draft with no error.
"""

from __future__ import annotations

from typing import cast

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ...configfiles import store
from ...configfiles.sources import ConfigFileError
from ...configfiles.workspace import ConfigFiles
from ...records import Record
from ...workflows.drafts import draft_copy
from ...workflows.library import MAX_BYTES as MAX_DRAFT
from ...workflows.library import Entry
from ...workflows.spans import parse
from ..configfiles import HASH, refusal
from .workflows import WORKFLOW_NAME, library_of, no_such, run_check

router = APIRouter()


class Draft(BaseModel):
    content: str = Field(max_length=MAX_DRAFT)


class DraftSave(Draft):
    # The hash of the file the editor loaded, so a save never overwrites a
    # change made since.
    base_hash: str = Field(alias="baseHash", pattern=HASH.pattern)


def _entry(request: Request, name: str) -> Entry | None:
    if not WORKFLOW_NAME.fullmatch(name):
        return None
    return library_of(request).find(name)


@router.post("/workflows/{name}/preview", response_model=None)
def preview(request: Request, name: str, draft: Draft) -> Record | JSONResponse:
    """The map of a draft of the workflow's file. It only reads, and it is a
    POST because the draft is too long for a URL."""
    if not WORKFLOW_NAME.fullmatch(name):
        return no_such()
    mapped = library_of(request).draft_map(name, draft.content)
    return no_such() if mapped is None else mapped


def _check_draft(request: Request, entry: Entry, content: str) -> Record | JSONResponse:
    # Archon names a workflow under --workflow-source by its file name, not by
    # the `name` the draft gives it, so a renamed draft is still found.
    known_as = entry.path.stem
    if not WORKFLOW_NAME.fullmatch(known_as):
        return JSONResponse(
            {"error": f"BeeHAIve cannot ask Archon about a file named {known_as}."},
            status_code=400,
        )
    try:
        with draft_copy(entry.path, entry.pack, content) as folder:
            return run_check(request, known_as, ["--workflow-source", str(folder)])
    except OSError:
        return JSONResponse(
            {"error": "BeeHAIve could not copy the workflow's pack to check it."},
            status_code=500,
        )


@router.post("/workflows/{name}/check-draft", response_model=None)
def check_draft(request: Request, name: str, draft: Draft) -> Record | JSONResponse:
    """Archon's check of a draft, as if it were the workflow's file."""
    entry = _entry(request, name)
    if entry is None:
        return no_such()
    return _check_draft(request, entry, draft.content)


@router.put("/workflows/{name}", response_model=None)
def save_workflow(
    request: Request, name: str, draft: DraftSave
) -> Record | JSONResponse:
    """Write a draft over the workflow's file once Archon accepts it."""
    entry = _entry(request, name)
    if entry is None:
        return no_such()
    parsed = parse(draft.content)
    given = parsed.data.get("name") if parsed.data else None
    renamed = given if isinstance(given, str) and given else entry.name
    if renamed != entry.name and library_of(request).find(renamed) is not None:
        return JSONResponse(
            {"error": f"Another workflow is already named {renamed}."},
            status_code=409,
        )
    checked = _check_draft(request, entry, draft.content)
    if isinstance(checked, JSONResponse):
        return checked
    if checked["valid"] is not True:
        return JSONResponse(
            {"error": "Archon would not load this draft, so it was not saved."}
            | checked,
            status_code=422,
        )
    files = cast(ConfigFiles, request.app.state.config_files)
    try:
        target = files.target(
            "archon", f"workflows/{library_of(request).rel(entry.path)}"
        )
        saved = store.save(target, draft.content, draft.base_hash)
    except ConfigFileError as error:
        return refusal(error)
    return {"hash": saved, "name": renamed, "issues": checked["issues"]}
