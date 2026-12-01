"""What Archon's HTTP API lacks, done through its CLI and files.

Triggers and schedules exist only in the CLI, so the console's Triggers page
reads and writes binding files and runs fixed `archon trigger` commands here.
The Pipeline page reads archon-home's ledger of where each open issue stands.
"""

from __future__ import annotations

import json
import logging
import socket
from pathlib import Path
from typing import cast

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from ..archon.cli import ArchonCli, ArchonCliError
from ..archon.pause import NOT_PAUSED, PauseRecord, pause_triggers, resume_triggers
from ..archon.pipeline import PipelineReader, pipelines
from ..archon.receipts import (
    RECEIPT_ID,
    ReceiptReader,
    Verdict,
    binding_health,
    check_capacity,
)
from ..archon.settings import ArchonSettings
from ..archon.triggers import (
    BindingError,
    NewBinding,
    Scheduler,
    TaskSwitch,
    TriggerStore,
    check_name,
    task_name,
)
from ..records import Record

router = APIRouter(prefix="/api/archon")
logger = logging.getLogger(__name__)

FIRE_TIMEOUT = 300.0
MAX_SWITCH = 500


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


def _settings(request: Request) -> ArchonSettings:
    return cast(ArchonSettings, request.app.state.archon_settings)


def _cli(request: Request) -> ArchonCli:
    return cast(ArchonCli, request.app.state.archon_cli)


def _store(request: Request) -> TriggerStore:
    return cast(TriggerStore, request.app.state.trigger_store)


def _scheduler(request: Request) -> Scheduler:
    return cast(Scheduler, request.app.state.scheduler)


def _pipeline(request: Request) -> PipelineReader:
    return cast(PipelineReader, request.app.state.pipeline)


def _receipts(request: Request) -> ReceiptReader:
    return cast(ReceiptReader, request.app.state.receipts)


def _pause(request: Request) -> PauseRecord:
    return cast(PauseRecord, request.app.state.pause_record)


def _while_paused(request: Request) -> JSONResponse | None:
    """A refusal for anything that would start a run or switch a task on
    while triggers are paused for a restart."""
    if _pause(request).read() is None:
        return None
    return JSONResponse(
        {
            "error": "Triggers are paused for a restart. Resume them first.",
            "detail": "",
        },
        status_code=409,
    )


def _record_failed() -> JSONResponse:
    logger.exception("The trigger pause record could not be written.")
    return JSONResponse(
        {"error": "The pause record could not be written. BeeHAIve's log has why."},
        status_code=500,
    )


def _capacity(request: Request, binding: NewBinding) -> Verdict:
    """Validates the binding, then asks whether Archon will take its capacity."""
    binding.validate()
    others = [s for s in _store(request).summaries() if s["name"] != binding.name]
    return check_capacity(_receipts(request), binding, others)


def _refused(verdict: Verdict) -> JSONResponse | None:
    if verdict.refusal is None:
        return None
    return JSONResponse({"error": verdict.refusal, "detail": ""}, status_code=400)


class PipelineRead(BaseModel):
    repository: str


class ScheduleSwitch(BaseModel):
    """Bindings whose Windows tasks go on or off together."""

    names: list[str] = Field(max_length=MAX_SWITCH)
    enabled: bool


def _switch_for(
    summary: Record | None, enabled: bool, config: Path
) -> TaskSwitch | str:
    """The task switch for one binding, or why it cannot be switched."""
    if summary is None:
        return "No such binding."
    name, cwd = str(summary["name"]), summary["cwd"]
    interval = summary["intervalSeconds"]
    if not enabled:
        return TaskSwitch(name, False, config)
    if not isinstance(cwd, str) or not isinstance(interval, int):
        return "The binding needs launch.cwd and schedule.intervalSeconds."
    return TaskSwitch(name, True, config, cwd, interval)


def _failed(
    error: BindingError | ArchonCliError | KeyError, status: int = 502
) -> JSONResponse:
    # A reply carries only BeeHAIve's own sentences and what a command printed,
    # never the text of an exception from Python or a library.
    message = "No such binding." if isinstance(error, KeyError) else error.message
    detail = error.detail if isinstance(error, ArchonCliError) else ""
    return JSONResponse({"error": message, "detail": detail}, status_code=status)


@router.get("/settings")
def settings(request: Request) -> dict[str, object]:
    archon = _settings(request)
    return {
        "url": archon.url,
        "home": str(archon.home),
        "binary": str(archon.binary),
        "defaultHome": archon.is_default_home,
    }


@router.get("/identity", response_model=None)
def identity(request: Request) -> dict[str, object] | JSONResponse:
    try:
        return {"identity": _cli(request).json(["trigger", "whoami"])}
    except ArchonCliError as error:
        return _failed(error)


@router.get("/triggers/bindings")
def bindings(request: Request) -> dict[str, object]:
    settings = _settings(request)
    return {
        "directory": str(_store(request).directory),
        "binary": str(settings.binary),
        "defaultHome": settings.is_default_home,
        "bindings": _store(request).summaries(),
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
        path = _store(request).create(binding)
    except BindingError as error:
        return _failed(error, 400)
    return {"binding": _store(request).summary(path.stem), "warning": verdict.warning}


@router.put("/triggers/bindings/{name}", response_model=None)
def update_binding(
    name: str, changes: BindingChanges, request: Request
) -> dict[str, object] | JSONResponse:
    store, scheduler = _store(request), _scheduler(request)
    try:
        before = store.summary(name)
    except (BindingError, KeyError) as error:
        return _failed(error, 404)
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
        return _failed(error, 400)
    after = store.summary(name)
    # The Windows task keeps the interval and folder it was installed with, so
    # a change to either reinstalls it. Every other field is read from the file
    # each time the task fires.
    interval, cwd = after["intervalSeconds"], after["cwd"]
    moved = (interval, cwd) != (before["intervalSeconds"], before["cwd"])
    rescheduled = False
    if moved and scheduler.supported and isinstance(interval, int):
        try:
            scheduled = any(
                task.get("name") == task_name(name) for task in scheduler.list()
            )
            if scheduled and isinstance(cwd, str):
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


@router.get("/triggers/health", response_model=None)
def health(request: Request) -> dict[str, object] | JSONResponse:
    """How each binding's newest fire went. `archon trigger list` says
    "matched" for a fire Archon then refused, so only its receipt shows it."""
    try:
        return {
            "bindings": binding_health(_receipts(request), _store(request).summaries())
        }
    except ArchonCliError as error:
        return _failed(error)


@router.delete("/triggers/bindings/{name}", response_model=None)
def delete_binding(name: str, request: Request) -> dict[str, object] | JSONResponse:
    # A Windows task left behind would keep firing a file that is gone, so the
    # task goes first, and a task that will not go keeps the file as well.
    # Archon's own history of past fires stays either way.
    store, scheduler = _store(request), _scheduler(request)
    try:
        store.existing(name)
        scheduled = scheduler.supported and any(
            task.get("name") == task_name(name) for task in scheduler.list()
        )
        if scheduled:
            scheduler.remove(name)
        store.delete(name)
    except (BindingError, KeyError) as error:
        return _failed(error, 404)
    except ArchonCliError as error:
        return _failed(error)
    except OSError:
        logger.exception("A binding file could not be deleted.")
        return JSONResponse(
            {"error": "The binding file could not be deleted. BeeHAIve's log has why."},
            status_code=500,
        )
    return {"deleted": True, "unscheduled": scheduled}


@router.post("/triggers/bindings/{name}/fire", response_model=None)
def fire(name: str, request: Request) -> dict[str, object] | JSONResponse:
    if (paused := _while_paused(request)) is not None:
        return paused
    try:
        path = _store(request).existing(name)
        # Run where the scheduled task runs: the binding's own folder.
        cwd = _store(request).summary(name)["cwd"]
        folder = Path(cwd) if isinstance(cwd, str) and Path(cwd).is_dir() else None
        result = _cli(request).run(
            ["trigger", "fire", "--config", str(path)],
            cwd=folder,
            timeout=FIRE_TIMEOUT,
        )
    except (BindingError, KeyError) as error:
        return _failed(error, 404)
    except ArchonCliError as error:
        return _failed(error)
    return {"ok": result.ok, "code": result.code, "output": result.output}


@router.get("/triggers/receipts", response_model=None)
def receipts(request: Request, limit: int = 50) -> dict[str, object] | JSONResponse:
    limit = max(1, min(limit, 1000))
    try:
        return {
            "receipts": _cli(request).json(["trigger", "list", "--limit", str(limit)])
        }
    except ArchonCliError as error:
        return _failed(error)


@router.get("/triggers/receipts/{receipt_id}", response_model=None)
def receipt(receipt_id: str, request: Request) -> dict[str, object] | JSONResponse:
    # The id becomes a CLI argument, so it may not look like an option.
    if not RECEIPT_ID.fullmatch(receipt_id):
        return JSONResponse({"error": "That is not a receipt id."}, status_code=400)
    try:
        result = _cli(request).run(["trigger", "inspect", receipt_id])
    except ArchonCliError as error:
        return _failed(error)
    try:
        return {"ok": result.ok, "receipt": json.loads(result.stdout)}
    except ValueError:
        return {"ok": result.ok, "text": result.output}


@router.get("/triggers/schedules", response_model=None)
def schedules(request: Request) -> dict[str, object] | JSONResponse:
    scheduler = _scheduler(request)
    if not scheduler.supported:
        return {"supported": False, "tasks": []}
    try:
        return {"supported": True, "tasks": scheduler.list()}
    except ArchonCliError as error:
        return _failed(error)


@router.put("/triggers/schedules", response_model=None)
def switch_schedules(
    form: ScheduleSwitch, request: Request
) -> dict[str, object] | JSONResponse:
    """Turn many bindings' tasks on or off in one Task Scheduler call.

    On resumes a disabled task and creates a missing one; off disables the
    task and keeps it, with its cadence and last run. Only bindings that exist
    are touched, so the browser cannot reach any other Archon- task. While
    triggers are paused only off is allowed, and it also takes the bindings
    out of the pause, so Resume leaves them off.
    """
    store = _store(request)
    try:
        names = list(dict.fromkeys(check_name(name) for name in form.names))
    except BindingError as error:
        return _failed(error, 400)
    if form.enabled and (paused := _while_paused(request)) is not None:
        return paused
    known = {str(summary["name"]): summary for summary in store.summaries()}
    outcomes: dict[str, Record] = {}
    switches: list[TaskSwitch] = []
    for name in names:
        switch = _switch_for(known.get(name), form.enabled, store.path_for(name))
        if isinstance(switch, str):
            outcomes[name] = {"name": name, "error": switch}
        else:
            switches.append(switch)
    if switches:
        try:
            for row in _scheduler(request).switch(switches):
                outcomes[str(row["name"])] = row
        except ArchonCliError as error:
            return _failed(error)
    silent: Record = {"error": "Task Scheduler did not report on this binding."}
    results = [outcomes.get(name, {"name": name} | silent) for name in names]
    if not form.enabled:
        try:
            _pause(request).forget(
                str(row["name"]) for row in results if "error" not in row
            )
        except OSError:
            return _record_failed()
    return {"results": results}


@router.put("/triggers/bindings/{name}/schedule", response_model=None)
def install_schedule(name: str, request: Request) -> dict[str, object] | JSONResponse:
    try:
        summary = _store(request).summary(name)
    except (BindingError, KeyError) as error:
        return _failed(error, 404)
    interval, cwd = summary["intervalSeconds"], summary["cwd"]
    if not isinstance(interval, int) or not isinstance(cwd, str):
        return JSONResponse(
            {"error": "The binding needs launch.cwd and schedule.intervalSeconds."},
            status_code=400,
        )
    # A new task starts on, so while paused it would fire behind the pause.
    if (paused := _while_paused(request)) is not None:
        return paused
    try:
        _scheduler(request).install(name, _store(request).existing(name), cwd, interval)
    except ArchonCliError as error:
        return _failed(error)
    return {"installed": True}


@router.get("/pipeline", response_model=None)
def pipeline(
    request: Request, repository: str | None = None
) -> dict[str, object] | JSONResponse:
    """The repositories a pbi queue serves, and the kept reading of one of them.

    A reading takes a GitHub snapshot and most of a minute, so a GET only
    returns what was read in the last five minutes; the POST below reads.
    """
    served = pipelines(_store(request).summaries())
    if repository is not None and repository not in served:
        return JSONResponse(
            {"error": "No pbi queue binding serves that repository."}, status_code=404
        )
    kept = _pipeline(request).kept(repository) if repository else None
    return {"repositories": sorted(served), "ledger": kept}


@router.post("/pipeline", response_model=None)
def read_pipeline(
    form: PipelineRead, request: Request
) -> dict[str, object] | JSONResponse:
    # The repository becomes a CLI argument, so only one a binding names will do.
    cwd = pipelines(_store(request).summaries()).get(form.repository)
    if cwd is None:
        return JSONResponse(
            {"error": "No pbi queue binding serves that repository."}, status_code=404
        )
    try:
        return {"ledger": _pipeline(request).read(form.repository, cwd)}
    except ArchonCliError as error:
        return _failed(error)


@router.delete("/triggers/bindings/{name}/schedule", response_model=None)
def remove_schedule(name: str, request: Request) -> dict[str, object] | JSONResponse:
    try:
        _scheduler(request).remove(name)
    except BindingError as error:
        return _failed(error, 404)
    except ArchonCliError as error:
        return _failed(error)
    return {"removed": True}


# A safe restart: pause the tasks, wait until no run is left, restart, resume.
# The console reads the runs from Archon's API and checks each one's
# metadata.execution_owner against the processes listed here.


@router.get("/triggers/pause")
def pause_status(request: Request) -> dict[str, object]:
    """Whether triggers are paused, and which bindings Resume turns back on.
    Only reads BeeHAIve's own file, so every page can ask."""
    pause = _pause(request).read()
    return pause.as_record() if pause else dict(NOT_PAUSED)


@router.post("/triggers/pause", response_model=None)
def pause(request: Request) -> dict[str, object] | JSONResponse:
    try:
        return pause_triggers(_pause(request), _scheduler(request), _store(request))
    except ArchonCliError as error:
        return _failed(error)
    except OSError:
        return _record_failed()


@router.post("/triggers/resume", response_model=None)
def resume(request: Request) -> dict[str, object] | JSONResponse:
    try:
        return resume_triggers(_pause(request), _scheduler(request), _store(request))
    except ArchonCliError as error:
        return _failed(error)
    except OSError:
        return _record_failed()


@router.get("/triggers/processes", response_model=None)
def archon_processes(request: Request) -> dict[str, object] | JSONResponse:
    # Archon records the host by its name, so only owners on this host can be checked.
    scheduler, host = _scheduler(request), socket.gethostname()
    if not scheduler.supported:
        return {"supported": False, "host": host, "pids": []}
    try:
        return {"supported": True, "host": host, "pids": scheduler.archon_processes()}
    except ArchonCliError as error:
        return _failed(error)
