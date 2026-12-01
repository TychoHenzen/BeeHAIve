"""A trigger pause for a safe restart, and the record that makes it undoable.

Pause disables every Archon- task that is on and writes down which ones it
turned off. Resume turns on only those, so a binding someone had disabled on
its own stays off. The record is BeeHAIve's own file, outside Archon's
folders. Triggers count as paused exactly while it exists.
"""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ..records import Record, as_dict, as_list, get_str
from .scheduler import TASK_PREFIX, Scheduler, TaskSwitch
from .triggers import NAME, TriggerStore


def default_pause_path() -> Path:
    # ASSUMPTION: the record belongs with the user's Task Scheduler tasks, not
    # with one checkout, since every BeeHAIve checkout drives the same tasks.
    # %LOCALAPPDATA% is per user and survives the restart the pause is for.
    base = os.environ.get("LOCALAPPDATA")
    root = Path(base) if base else Path.home() / "AppData" / "Local"
    return root / "BeeHAIve" / "trigger-pause.json"


@dataclass(frozen=True)
class Pause:
    """The bindings whose tasks Pause turned off and Resume will turn on."""

    names: tuple[str, ...]
    since: str | None

    def as_record(self) -> Record:
        return {"paused": True, "names": list(self.names), "since": self.since}


NOT_PAUSED: Record = {"paused": False, "names": [], "since": None}


class PauseRecord:
    """The pause file. Reads need no lock: a write replaces the whole file."""

    def __init__(self, path: Path) -> None:
        self.path = path
        # Held across a whole pause, resume or forget, Task Scheduler call
        # included, so two of them never interleave their reads and writes.
        self.lock = threading.Lock()

    def read(self) -> Pause | None:
        """The pause, or None when triggers are not paused. A file that does
        not parse, or cannot be read, still means paused, with nothing to
        turn back on."""
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError:
            return Pause((), None)
        try:
            loaded: object = json.loads(text)
        except ValueError:
            loaded = None
        document = as_dict(loaded) or {}
        names = _names(as_list(document.get("names")))
        return Pause(tuple(names), get_str(document, "since"))

    def write(self, pause: Pause) -> None:
        """Keep the pause, or remove the file when it holds no binding."""
        if not pause.names:
            self.path.unlink(missing_ok=True)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        document = {"names": list(pause.names), "since": pause.since}
        partial = self.path.with_name(self.path.name + ".partial")
        partial.write_text(json.dumps(document, indent=2), encoding="utf-8")
        os.replace(partial, self.path)

    def forget(self, names: Iterable[str]) -> None:
        """Drop bindings someone switched off during the pause, so Resume
        leaves them off."""
        dropped = set(names)
        with self.lock:
            pause = self.read()
            if pause is None or not dropped & set(pause.names):
                return
            kept = tuple(name for name in pause.names if name not in dropped)
            self.write(Pause(kept, pause.since))


def _names(items: Iterable[object]) -> list[str]:
    valid = (item for item in items if isinstance(item, str) and NAME.fullmatch(item))
    return list(dict.fromkeys(valid))


def _task_states(scheduler: Scheduler) -> dict[str, str]:
    """Each Archon- task's state, by binding name."""
    states: dict[str, str] = {}
    for task in scheduler.list():
        name = get_str(task, "name") or ""
        binding = name.removeprefix(TASK_PREFIX)
        if name.startswith(TASK_PREFIX) and NAME.fullmatch(binding):
            states[binding] = get_str(task, "state") or "Unknown"
    return states


def _outcomes(
    scheduler: Scheduler, store: TriggerStore, names: list[str], enabled: bool
) -> dict[str, Record]:
    # cwd and interval stay empty: switching on a task that vanished since the
    # listing then fails, where it would otherwise create a new one.
    switches = [TaskSwitch(name, enabled, store.path_for(name)) for name in names]
    rows = scheduler.switch(switches) if switches else []
    return {str(row["name"]): row for row in rows}


def _failure(name: str, row: Record | None) -> Record:
    if row is None:
        return {"name": name, "error": "Task Scheduler did not report on this task."}
    error = get_str(row, "error")
    state = get_str(row, "state") or "Unknown"
    return {"name": name, "error": error or f"Task Scheduler left it {state}."}


def pause_triggers(
    record: PauseRecord, scheduler: Scheduler, store: TriggerStore
) -> Record:
    """Disable every Archon- task that is on, the ones of a deleted binding
    included, and add them to the record. Runs already going keep going."""
    with record.lock:
        on = [
            name
            for name, state in _task_states(scheduler).items()
            if state != "Disabled"
        ]
        before = record.read()
        since = before.since if before else datetime.now(UTC).isoformat()
        held = before.names if before else ()
        # Written first, so a crash halfway through still leaves a record of
        # every task that may be off.
        record.write(Pause(tuple(dict.fromkeys([*held, *on])), since))
        rows = _outcomes(scheduler, store, on, enabled=False)
        states = {name: get_str(rows.get(name), "state") for name in on}
        off = [name for name in on if states[name] == "Disabled"]
        # A task deleted since the listing fires nothing, so it did not fail.
        failed = [
            _failure(name, rows.get(name))
            for name in on
            if states[name] not in ("Disabled", "Absent")
        ]
        pause = Pause(tuple(dict.fromkeys([*held, *off])), since)
        record.write(pause)
    shown = pause.as_record() if pause.names else NOT_PAUSED
    return shown | {"failed": failed}


def resume_triggers(
    record: PauseRecord, scheduler: Scheduler, store: TriggerStore
) -> Record:
    """Turn back on the recorded tasks that are still there and still off.
    A task removed during the pause stays removed; one that will not switch
    on stays in the record for the next Resume."""
    with record.lock:
        pause = record.read()
        if pause is None:
            nothing: list[str] = []
            return NOT_PAUSED | {"resumed": nothing, "failed": nothing}
        states = _task_states(scheduler)
        waiting = [name for name in pause.names if states.get(name) == "Disabled"]
        rows = _outcomes(scheduler, store, waiting, enabled=True)
        resumed = [name for name in waiting if _switched_on(rows.get(name))]
        kept = tuple(name for name in waiting if name not in resumed)
        record.write(Pause(kept, pause.since))
    failed = [_failure(name, rows.get(name)) for name in kept]
    shown = Pause(kept, pause.since).as_record() if kept else NOT_PAUSED
    return shown | {"resumed": resumed, "failed": failed}


def _switched_on(row: Record | None) -> bool:
    state = get_str(row, "state")
    return state is not None and state not in ("Disabled", "Absent")
