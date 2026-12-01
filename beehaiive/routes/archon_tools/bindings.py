"""Creating, listing, editing and deleting binding files."""

from __future__ import annotations

import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ...archon.cli import ArchonCliError
from ...archon.receipts import Verdict, check_capacity
from ...archon.triggers import BindingError, NewBinding
from .common import failed, receipts_of, scheduler_of, settings_of, store_of
from .stopping import not_stopped, scheduled, stop_one

router = APIRouter()
logger = logging.getLogger(__name__)


class BindingChanges(BaseModel):
    """What an edit may change. The name, ids and run-as user stay fixed: the
    name is also the file, the Windows task and what queue inputs point at."""

    workflow: str
    cwd: str
    resource: str
    host_id: str = Field(alias="hostId")
    interval_seconds: int = Field(alias="intervalSeconds")
    inputs: dict[str, str] = Field(default_factory=dict[str, str])
    overlap: str = "skip"
    capacity: int = 1
    isolation: str = "worktree"

    def binding(
        self, name: str, run_as_user_id: str, run_at_load: bool = False
    ) -> NewBinding:
        return NewBinding(
            name=name.strip(),
            workflow=self.workflow.strip(),
            cwd=self.cwd.strip(),
            resource=self.resource,
            host_id=self.host_id.strip(),
            run_as_user_id=run_as_user_id.strip(),
            interval_seconds=self.interval_seconds,
            inputs=self.inputs,
            overlap=self.overlap,
            capacity=self.capacity,
            isolation=self.isolation,
            run_at_load=run_at_load,
        )


class BindingForm(BindingChanges):
    name: str
    run_as_user_id: str = Field(alias="runAsUserId")
    run_at_load: bool = Field(default=False, alias="runAtLoad")

    def new_binding(self) -> NewBinding:
        return self.binding(self.name, self.run_as_user_id, self.run_at_load)


def _capacity(request: Request, binding: NewBinding) -> Verdict:
    """Validates the binding, then asks whether Archon will take its capacity."""
    binding.validate()
    others = [s for s in store_of(request).summaries() if s["name"] != binding.name]
    return check_capacity(receipts_of(request), binding, others)


def _refused(verdict: Verdict) -> JSONResponse | None:
    if verdict.refusal is None:
        return None
    return JSONResponse({"error": verdict.refusal, "detail": ""}, status_code=400)


@router.get("/triggers/bindings")
def bindings(request: Request) -> dict[str, object]:
    settings = settings_of(request)
    return {
        "directory": str(store_of(request).directory),
        "binary": str(settings.binary),
        "defaultHome": settings.is_default_home,
        "bindings": store_of(request).summaries(),
    }


@router.post("/triggers/bindings", response_model=None)
def create_binding(
    form: BindingForm, request: Request
) -> dict[str, object] | JSONResponse:
    binding = form.new_binding()
    try:
        verdict = _capacity(request, binding)
        refused = _refused(verdict)
        if refused is not None:
            return refused
        path = store_of(request).create(binding)
    except BindingError as error:
        return failed(error, 400)
    return {"binding": store_of(request).summary(path.stem), "warning": verdict.warning}


@router.put("/triggers/bindings/{name}", response_model=None)
def update_binding(
    name: str, changes: BindingChanges, request: Request
) -> dict[str, object] | JSONResponse:
    store, scheduler = store_of(request), scheduler_of(request)
    try:
        before = store.summary(name)
    except (BindingError, KeyError) as error:
        return failed(error, 404)
    run_as = before["runAsUserId"]
    if before["error"] is not None or not isinstance(run_as, str):
        return JSONResponse(
            {"error": "This file is not a binding, so it cannot be edited."},
            status_code=400,
        )
    binding = changes.binding(name, run_as)
    # Archon reads the capacity only for the resource a fire declares, so an
    # edit that keeps both cannot be refused for them.
    kept = (binding.resource.strip(), binding.capacity) == (
        before["resource"],
        before["capacity"],
    )
    try:
        verdict = Verdict() if kept else _capacity(request, binding)
        refused = _refused(verdict)
        if refused is not None:
            return refused
        path = store.update(binding)
    except BindingError as error:
        return failed(error, 400)
    after = store.summary(name)
    # The Windows task keeps the interval and folder it was installed with, so
    # a change to either reinstalls it. Every other field is read from the file
    # each time the task fires.
    interval, cwd = after["intervalSeconds"], after["cwd"]
    moved = (interval, cwd) != (before["intervalSeconds"], before["cwd"])
    rescheduled = False
    if moved and scheduler.supported and isinstance(interval, int):
        try:
            if scheduled(scheduler, name) and isinstance(cwd, str):
                scheduler.install(name, path, cwd, interval)
                rescheduled = True
        except ArchonCliError as error:
            return JSONResponse(
                {
                    "error": "The binding is saved, but its Windows task still "
                    "runs on the old schedule. Unschedule and schedule it again.",
                    "detail": error.detail or error.message,
                },
                status_code=502,
            )
    return {"binding": after, "rescheduled": rescheduled, "warning": verdict.warning}


@router.delete("/triggers/bindings/{name}", response_model=None)
def delete_binding(name: str, request: Request) -> dict[str, object] | JSONResponse:
    # A Windows task left behind would keep firing a file that is gone, so the
    # task goes first, and a task that will not go keeps the file as well.
    # Then the starts the binding queued are withdrawn, as Unschedule does.
    # One that will not go keeps the file too: its ids are how they are found.
    # Archon's own history of past fires stays either way.
    store, scheduler = store_of(request), scheduler_of(request)
    try:
        summary = store.summary(name)
        unscheduled = scheduled(scheduler, name)
        if unscheduled:
            scheduler.remove(name)
    except (BindingError, KeyError) as error:
        return failed(error, 404)
    except ArchonCliError as error:
        return failed(error)
    stop = stop_one(request, name, summary)
    if stop["stopped"] is not True:
        return not_stopped(stop)
    try:
        store.delete(name)
    except (BindingError, KeyError) as error:
        return failed(error, 404)
    except OSError:
        logger.exception("A binding file could not be deleted.")
        return JSONResponse(
            {"error": "The binding file could not be deleted. BeeHAIve's log has why."},
            status_code=500,
        )
    return {"deleted": True, "unscheduled": unscheduled, "stop": stop}
