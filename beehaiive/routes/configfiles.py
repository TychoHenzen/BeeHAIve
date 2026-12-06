"""The Config page's API: list a tab, read a file, save or delete it, switch a plugin.

A file is named by a source id and a relative path, never an absolute path;
`ConfigFiles.target` checks both against the source's rules before anything
touches the disk.
"""

from __future__ import annotations

import re
from typing import cast

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ..configfiles import store
from ..configfiles.catalog import Catalog
from ..configfiles.effective import Effective
from ..configfiles.sources import ConfigFileError, ConflictError
from ..configfiles.workspace import ConfigFiles
from ..records import Record

router = APIRouter(prefix="/api/config")

HASH = re.compile(r"[0-9a-f]{64}")
FILE_TABS = frozenset(
    {"instructions", "memory", "skills", "agents", "settings", "archon"}
)
EFFECTIVE_TABS = frozenset({"hooks", "plugins", "mcp"})


class FileSave(BaseModel):
    source: str
    path: str
    content: str
    # The hash the editor loaded, or None to create a file that must not exist.
    base_hash: str | None = Field(default=None, alias="baseHash")


class PluginSwitch(BaseModel):
    enabled: bool


def _files(request: Request) -> ConfigFiles:
    return cast(ConfigFiles, request.app.state.config_files)


def refusal(error: ConfigFileError) -> JSONResponse:
    """The answer to a refused read, save or delete, with the current hash
    when the file changed since the editor loaded it."""
    body: Record = {"error": error.message}
    if isinstance(error, ConflictError):
        body["hash"] = error.current
    return JSONResponse(body, status_code=error.status)


def _bad_hash(value: str | None) -> JSONResponse | None:
    if value is None or HASH.fullmatch(value):
        return None
    return JSONResponse({"error": "That is not a file hash."}, status_code=400)


@router.get("/tabs/{tab}", response_model=None)
def tab(tab: str, request: Request) -> Record | JSONResponse:
    catalog = Catalog(_files(request))
    if tab in FILE_TABS:
        return catalog.tab(tab)
    if tab in EFFECTIVE_TABS:
        effective = Effective(catalog)
        listings = {
            "hooks": effective.hooks,
            "plugins": effective.plugins,
            "mcp": effective.mcp,
        }
        return listings[tab]()
    return JSONResponse({"error": "No such tab."}, status_code=404)


@router.get("/file", response_model=None)
def read_file(source: str, path: str, request: Request) -> Record | JSONResponse:
    try:
        return store.view(_files(request).target(source, path))
    except ConfigFileError as error:
        return refusal(error)


@router.put("/file", response_model=None)
def save_file(form: FileSave, request: Request) -> Record | JSONResponse:
    if (bad := _bad_hash(form.base_hash)) is not None:
        return bad
    try:
        target = _files(request).target(form.source, form.path)
        return {"hash": store.save(target, form.content, form.base_hash)}
    except ConfigFileError as error:
        return refusal(error)


@router.delete("/file", response_model=None)
def delete_file(
    source: str, path: str, hash: str, request: Request
) -> Record | JSONResponse:
    if (bad := _bad_hash(hash)) is not None:
        return bad
    try:
        store.delete(_files(request).target(source, path), hash)
    except ConfigFileError as error:
        return refusal(error)
    return {"deleted": True}


@router.put("/plugins/{plugin}", response_model=None)
def switch_plugin(
    plugin: str, form: PluginSwitch, request: Request
) -> Record | JSONResponse:
    try:
        _files(request).set_plugin_enabled(plugin, form.enabled)
    except ConfigFileError as error:
        return refusal(error)
    return {"plugin": plugin, "enabled": form.enabled}
