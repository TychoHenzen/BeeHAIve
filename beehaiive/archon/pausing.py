"""Pause and Resume: switch the Archon- tasks and keep the pause record in step.

Pause disables every Archon- task that is on and adds them to the record.
Resume turns on only the recorded ones. Both refuse, and change nothing, when
the record exists but cannot be read.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime

from ..records import Record, get_str
from .pause import NOT_PAUSED, Pause
from .pause_record import PauseRecord
from .scheduler import TASK_PREFIX, Scheduler, TaskSwitch
from .triggers import NAME, TriggerStore


def pause_triggers(
    record: PauseRecord, scheduler: Scheduler, store: TriggerStore
) -> Record:
    """Disable every Archon- task that is on, the ones of a deleted binding
    included, and add them to the record. Runs already going keep going."""
    with record.lock:
        before = record.load() or Pause((), datetime.now(UTC).isoformat())
        on = [
            name
            for name, state in _task_states(scheduler).items()
            if state != "Disabled"
        ]
        # Written first, so a crash halfway through still leaves a record of
        # every task that may be off.
        record.write(before.adding(on))
        rows = _outcomes(scheduler, _switches(store, on, enabled=False))
        pause = before.adding(_in_state(rows, on, "Disabled"))
        record.write(pause)
    return pause.shown() | {"failed": _refused(rows, on)}


def resume_triggers(
    record: PauseRecord, scheduler: Scheduler, store: TriggerStore
) -> Record:
    """Turn back on the recorded tasks that are still there and still off.
    A task removed during the pause stays removed; one that will not switch
    on stays in the record for the next Resume."""
    with record.lock:
        pause = record.load()
        if pause is None:
            nothing: list[str] = []
            return NOT_PAUSED | {"resumed": nothing, "failed": nothing}
        waiting = _disabled(scheduler, pause.names)
        rows = _outcomes(scheduler, _switches(store, waiting, enabled=True))
        resumed = [name for name in waiting if _switched_on(rows.get(name))]
        kept = Pause(tuple(waiting), pause.since).without(resumed)
        record.write(kept)
    failed = [_failure(name, rows.get(name)) for name in kept.names]
    return kept.shown() | {"resumed": resumed, "failed": failed}


def _binding(task: Record) -> str | None:
    """The binding an Archon- task fires, or None for any other task."""
    name = get_str(task, "name") or ""
    binding = name.removeprefix(TASK_PREFIX)
    if binding == name or not NAME.fullmatch(binding):
        return None
    return binding


def _task_states(scheduler: Scheduler) -> dict[str, str]:
    """Each Archon- task's state, by binding name."""
    states: dict[str, str] = {}
    for task in scheduler.list():
        if binding := _binding(task):
            states[binding] = get_str(task, "state") or "Unknown"
    return states


def _disabled(scheduler: Scheduler, names: Iterable[str]) -> list[str]:
    """The named bindings whose task is there and switched off."""
    states = _task_states(scheduler)
    return [name for name in names if states.get(name) == "Disabled"]


def _switches(store: TriggerStore, names: list[str], enabled: bool) -> list[TaskSwitch]:
    # cwd and interval stay empty: switching on a task that vanished since the
    # listing then fails, where it would otherwise create a new one.
    return [TaskSwitch(name, enabled, store.path_for(name)) for name in names]


def _outcomes(scheduler: Scheduler, switches: list[TaskSwitch]) -> dict[str, Record]:
    """Task Scheduler's answer for each switched task, by binding name."""
    if not switches:
        return {}
    return {str(row["name"]): row for row in scheduler.switch(switches)}


def _in_state(rows: dict[str, Record], names: list[str], state: str) -> list[str]:
    return [name for name in names if get_str(rows.get(name), "state") == state]


def _refused(rows: dict[str, Record], names: list[str]) -> list[Record]:
    """The tasks that did not switch off. One deleted since the listing fires
    nothing, so it did not fail."""
    left = ("Disabled", "Absent")
    return [
        _failure(name, rows.get(name))
        for name in names
        if get_str(rows.get(name), "state") not in left
    ]


def _failure(name: str, row: Record | None) -> Record:
    if row is None:
        return {"name": name, "error": "Task Scheduler did not report on this task."}
    error = get_str(row, "error")
    state = get_str(row, "state") or "Unknown"
    return {"name": name, "error": error or f"Task Scheduler left it {state}."}


def _switched_on(row: Record | None) -> bool:
    state = get_str(row, "state")
    return state is not None and state not in ("Disabled", "Absent")
