"""The Workflows page: what each workflow does, why, and where its data goes.

The map is read from the workflow files under Archon's home, so it keeps the
comments that Archon's own viewer drops. A workflow Archon bundles has no file
there, so its map comes from Archon's API and has no comments. The check runs
`archon validate workflows <name>` and names the node each issue is about.
"""

from __future__ import annotations

import asyncio
import json
import re
import threading
from collections.abc import Callable
from typing import cast
from urllib.parse import quote

import httpx2
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from ...archon.cli import ArchonCliError
from ...records import Record, as_dict, as_list, get_str
from ...workflows import WorkflowLibrary
from ...workflows.library import first_paragraph, workflow_map
from ...workflows.nodes import Place
from .common import cli_of, failed, settings_of

router = APIRouter()
# A workflow name becomes part of a path to Archon's API and an argument to its
# CLI, so it starts with a letter or digit and can never read as an option.
WORKFLOW_NAME = re.compile(r"[A-Za-z0-9][\w.-]{0,127}")
_TIMEOUT = 5.0
# Archon's validator loads every workflow and its commands, which takes a few
# seconds on its own and longer while runs keep the machine busy.
_CHECK_TIMEOUT = 120.0
# An issue without a nodeId still names its node in the message, for example
# "Node 'assess' depends_on unknown node 'x'".
_NODE_IN_MESSAGE = re.compile(r"Node '([^']+)'")
# One check at a time: each one starts an Archon process that loads every
# workflow, so a second tab or a double click must not start another.
_CHECKING = threading.Lock()


def library_of(request: Request) -> WorkflowLibrary:
    return cast(WorkflowLibrary, request.app.state.workflows)


def no_such() -> JSONResponse:
    return JSONResponse({"error": "No workflow has that name."}, status_code=404)


async def _archon_get(request: Request, path: str) -> tuple[int, Record | None]:
    """Archon's status and reply for a GET; status 0 when Archon is down."""
    http = cast(httpx2.AsyncClient, request.app.state.archon_http)
    try:
        response = await http.get(path, timeout=_TIMEOUT)
    except httpx2.HTTPError:
        return 0, None
    try:
        body = as_dict(response.json())
    except ValueError:
        body = None
    return response.status_code, body


@router.get("/workflows", response_model=None)
async def list_workflows(request: Request) -> dict[str, object]:
    """The workflow files in Archon's home, and the workflows Archon bundles."""
    rows = await asyncio.to_thread(library_of(request).catalog)
    status, listing = await _archon_get(request, "/api/workflows")
    known = {row["name"] for row in rows}
    bundled: list[Record] = []
    for item in as_list((listing or {}).get("workflows")):
        entry = as_dict(item) or {}
        workflow = as_dict(entry.get("workflow")) or {}
        name = get_str(workflow, "name")
        if name and name not in known:
            bundled.append(
                {
                    "name": name,
                    "description": first_paragraph(workflow.get("description")),
                    # ASSUMPTION: a workflow Archon lists that has no file in
                    # its home is one Archon ships, unless Archon says where
                    # it came from.
                    "source": get_str(entry, "source") or "bundled",
                }
            )
    bundled.sort(key=lambda row: str(row["name"]))
    return {"workflows": rows, "bundled": bundled, "archonAnswered": status == 200}


@router.get("/workflows/{name}", response_model=None)
async def workflow(request: Request, name: str) -> Record | JSONResponse:
    """One workflow's map: its nodes, why each is there, what each does, and
    where each one's data comes from and goes."""
    if not WORKFLOW_NAME.fullmatch(name):
        return no_such()
    mapped = await asyncio.to_thread(library_of(request).map, name)
    if mapped is not None:
        return mapped
    status, reply = await _archon_get(request, f"/api/workflows/{quote(name)}")
    if status == 0:
        return JSONResponse(
            {
                "error": "Archon is not answering, and only Archon knows the "
                "workflows it bundles."
            },
            status_code=502,
        )
    if status >= 500:
        return JSONResponse(
            {"error": f"Archon failed to load the workflow (HTTP {status})."},
            status_code=502,
        )
    reply = reply or {}
    # `authored` is the workflow as written, with each include still one node;
    # `workflow` has the includes already opened up and renamed.
    definition = as_dict(reply.get("authored")) or as_dict(reply.get("workflow"))
    if status != 200 or definition is None:
        return no_such()
    mapped = workflow_map(definition, (), Place(None, None, None, ()), None)
    no_includers: list[str] = []
    return mapped | {
        "name": name,
        "source": get_str(reply, "source") or "bundled",
        "file": None,
        "pack": "",
        "entrypoint": False,
        "includedBy": no_includers,
        "hash": None,
        "error": None,
    }


@router.post("/workflows/{name}/check", response_model=None)
def check_workflow(request: Request, name: str) -> Record | JSONResponse:
    """Archon's own check of a workflow: whether it loads, and each issue with
    the node it is about. It starts Archon's validator, which only reads, so
    it is a POST like every other route that starts a process."""
    if not WORKFLOW_NAME.fullmatch(name):
        return no_such()
    return run_check(request, name, [])


def run_check(request: Request, name: str, more: list[str]) -> Record | JSONResponse:
    """Archon's verdict on the workflow it knows as `name`, from
    `archon validate workflows <name> --json` plus `more`, one check at a time.
    """
    try:
        return checker(request)(name, more)
    except CheckBusy:
        return JSONResponse(
            {
                "error": "Archon is already checking a workflow. "
                "Try again when that check is done.",
                "detail": "",
            },
            status_code=409,
        )
    except ArchonCliError as error:
        return failed(error)


class CheckBusy(Exception):
    """Another check holds Archon's validator."""


Check = Callable[[str, list[str]], Record]


def checker(request: Request, wait: float = 0.0) -> Check:
    """A check that runs without the request, for work that outlives it. It
    waits up to `wait` seconds for another check to end, then raises
    CheckBusy, and raises ArchonCliError when Archon fails."""
    cli = cli_of(request)
    home = settings_of(request).home

    def check(name: str, more: list[str]) -> Record:
        taken = (
            _CHECKING.acquire(timeout=wait)
            if wait > 0
            else _CHECKING.acquire(blocking=False)
        )
        if not taken:
            raise CheckBusy
        args = ["validate", "workflows", name, "--json", *more]
        try:
            result = cli.run(args, cwd=home, timeout=_CHECK_TIMEOUT)
        finally:
            _CHECKING.release()
        checked = read_check(result.stdout, name)
        if isinstance(checked, str):
            raise ArchonCliError(checked, result.output)
        return checked

    return check


def read_check(stdout: str, name: str) -> Record | str:
    """The validator's verdict on one workflow, or what went wrong reading it.

    Archon exits 1 when a workflow is invalid, so the document decides, not
    the exit code. A name Archon does not know comes back as an `error` with
    no `ok` field."""
    try:
        document = as_dict(json.loads(stdout))
    except ValueError:
        document = None
    if document is None:
        return "archon validate did not print JSON."
    error = get_str(document, "error")
    if error or document.get("ok") is False:
        return error or "archon validate failed."
    for item in as_list(document.get("results")):
        result = as_dict(item) or {}
        if get_str(result, "workflowName") == name:
            issues = [_issue(as_dict(i) or {}) for i in as_list(result.get("issues"))]
            return {"valid": result.get("valid") is True, "issues": issues}
    return f"archon validate did not report on {name}."


def _issue(raw: Record) -> Record:
    message = get_str(raw, "message") or ""
    node = get_str(raw, "nodeId") or ""
    if not node:
        named = _NODE_IN_MESSAGE.search(message)
        node = named.group(1) if named else ""
    return {
        "level": get_str(raw, "level") or "error",
        "code": get_str(raw, "code") or "",
        "node": node,
        "field": get_str(raw, "field") or "",
        "message": message,
        "hint": get_str(raw, "hint") or "",
    }
