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
from pydantic import BaseModel, Field, field_validator

from ...configfiles import store
from ...configfiles.sources import ConfigFileError
from ...configfiles.workspace import ConfigFiles
from ...records import Record
from ...workflows.drafts import draft_copy
from ...workflows.library import MAX_BYTES as MAX_DRAFT
from ...workflows.library import Entry
from ...workflows.spans import parse
from ..configfiles import HASH, refusal
from .common import store_of
from .workflows import WORKFLOW_NAME, library_of, no_such, run_check

router = APIRouter()


class Draft(BaseModel):
    content: str

    @field_validator("content")
    @classmethod
    def _fits(cls, content: str) -> str:
        # The library reads no file over MAX_DRAFT bytes, so a larger save
        # would take the workflow off the page. Bytes, not characters, count.
        if len(content.encode("utf-8")) > MAX_DRAFT:
            raise ValueError(
                f"The draft is over {MAX_DRAFT // 1024} KiB, "
                "the most BeeHAIve reads from a workflow file."
            )
        return content


class DraftSave(Draft):
    # The hash of the file the editor loaded, so a save never overwrites a
    # change made since.
    base_hash: str = Field(alias="baseHash", pattern=HASH.pattern)


def entry_of(request: Request, name: str) -> Entry | None:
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
    entry = entry_of(request, name)
    if entry is None:
        return no_such()
    return _check_draft(request, entry, draft.content)


def _rename_refused(request: Request, old: str, new: str) -> JSONResponse | None:
    """Why a save may not rename workflow `old` to `new`, if it may not.

    Archon finds an included workflow and a binding's workflow by name, so a
    rename would break each of them on its next run while the renamed file
    itself still checks clean."""
    library = library_of(request)
    if library.find(new) is not None:
        return JSONResponse(
            {"error": f"Another workflow is already named {new}."}, status_code=409
        )
    includers = library.included_by(old)
    bindings = sorted(
        str(summary["name"])
        for summary in store_of(request).summaries()
        if summary.get("workflow") == old
    )
    if not includers and not bindings:
        return None
    users = [f"workflow {n}" for n in includers] + [
        f"trigger binding {n}" for n in bindings
    ]
    return JSONResponse(
        {
            "error": f"{old} cannot be renamed, because these start it by that "
            f"name: {', '.join(users)}. Change them first."
        },
        status_code=409,
    )


@router.put("/workflows/{name}", response_model=None)
def save_workflow(
    request: Request, name: str, draft: DraftSave
) -> Record | JSONResponse:
    """Write a draft over the workflow's file once Archon accepts it."""
    entry = entry_of(request, name)
    if entry is None:
        return no_such()
    parsed = parse(draft.content)
    given = parsed.data.get("name") if parsed.data else None
    renamed = given if isinstance(given, str) and given else entry.name
    if renamed != entry.name:
        refused = _rename_refused(request, entry.name, renamed)
        if refused is not None:
            return refused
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
