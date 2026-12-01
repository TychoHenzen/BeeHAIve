"""Disable stops a binding as Unschedule does: once its task is off, the starts
Archon still holds queued for it are withdrawn."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from beehaiive.archon.cli import CliResult
from tests.archon_fakes import (
    ACTION,
    ArchonHarness,
    printed,
)
from tests.trigger_queue import (
    NAME,
    OTHER,
    add_binding,
    live_run,
    with_queue,
)

MERGE = "pbi:github.com/o/repo:merge"
SWITCH = "/api/archon/triggers/schedules"


def task_states(harness: ArchonHarness, states: dict[str, str]) -> None:
    """What Task Scheduler reports each binding's task is after a switch."""
    rows = [
        {"name": f"Archon-{name}", "state": state} for name, state in states.items()
    ]
    harness.scheduler_runner.answers["-Action Apply"] = printed(rows)


def switch(harness: ArchonHarness, enabled: bool, *names: str) -> list[dict[str, Any]]:
    answer = harness.client.put(
        SWITCH, json={"names": list(names), "enabled": enabled}, headers=ACTION
    )
    assert answer.status_code == 200
    return answer.json()["results"]


def test_disabling_withdraws_every_start_the_binding_queued(tmp_path: Path) -> None:
    # A disabled task no longer fires, but the merge queue's fires would still
    # start what the binding queued: the bug Disable was meant to stop.
    harness, queue = with_queue(tmp_path)
    for _ in range(3):
        queue.add(NAME, "queued")
    queue.add(NAME, "admitted")
    queue.runs = [live_run(NAME, "paused", "quota")]
    task_states(harness, {NAME: "Disabled"})

    (row,) = switch(harness, False, NAME)

    assert "queued" not in queue.statuses(NAME)
    assert row["state"] == "Disabled"
    stop = row["stop"]
    assert stop["stopped"] is True
    assert [s["requestId"] for s in stop["withdrawn"]] == [
        "req-0000",
        "req-0001",
        "req-0002",
    ]
    assert [run["id"] for run in stop["live"]] == ["run-refine-queue-paused"]
    # The task stays, disabled, with its interval.
    assert not any("Remove" in call for call in harness.scheduler_runner.calls)


def test_disable_all_reads_archon_once_for_every_binding(tmp_path: Path) -> None:
    harness, queue = with_queue(tmp_path)
    add_binding(harness, tmp_path, OTHER, MERGE)
    for name, resource in ((NAME, "pbi:github.com/o/repo:refine"), (OTHER, MERGE)):
        queue.add(name, "queued", resource=resource)
        queue.add(name, "admitted", resource=resource)
    task_states(harness, {NAME: "Disabled", OTHER: "Disabled"})

    rows = switch(harness, False, NAME, OTHER)

    assert queue.statuses(NAME) == queue.statuses(OTHER) == ["withdrawn", "admitted"]
    assert [len(row["stop"]["withdrawn"]) for row in rows] == [1, 1]
    commands = [call[1:3] for call in harness.runner.calls]
    # Both bindings run in one folder, so its live runs are listed once too.
    assert commands.count(["trigger", "list"]) == 1
    assert commands.count(["workflow", "status"]) == 1


def test_a_task_still_firing_keeps_its_queued_starts(tmp_path: Path) -> None:
    # A task Task Scheduler would not disable still fires the binding, so
    # nothing is withdrawn, as when Unschedule cannot remove the task.
    harness, queue = with_queue(tmp_path)
    queue.add(NAME, "queued")
    harness.scheduler_runner.answers["-Action Apply"] = CliResult(1, "", "denied")

    (refused_row,) = switch(harness, False, NAME)
    task_states(harness, {NAME: "Ready"})
    (ready_row,) = switch(harness, False, NAME)

    assert refused_row["error"] == "Task Scheduler refused the change. denied"
    assert "stop" not in refused_row and "stop" not in ready_row
    assert queue.statuses(NAME) == ["queued"]
    assert harness.runner.calls == []


def test_enabling_withdraws_nothing(tmp_path: Path) -> None:
    harness, queue = with_queue(tmp_path)
    queue.add(NAME, "queued")
    task_states(harness, {NAME: "Ready"})

    (row,) = switch(harness, True, NAME)

    assert row == {"name": NAME, "state": "Ready"}
    assert queue.statuses(NAME) == ["queued"]
    assert harness.runner.calls == []


def test_disabling_again_retries_a_start_that_would_not_go(tmp_path: Path) -> None:
    harness, queue = with_queue(tmp_path)
    queue.add(NAME, "queued")
    queue.add(NAME, "admitted")
    queue.stuck.add("req-0000")
    task_states(harness, {NAME: "Disabled"})

    (first,) = switch(harness, False, NAME)
    queue.stuck.clear()
    (second,) = switch(harness, False, NAME)

    assert first["stop"]["stopped"] is False
    assert [s["requestId"] for s in first["stop"]["failed"]] == ["req-0000"]
    assert second["stop"]["stopped"] is True
    assert queue.statuses(NAME) == ["withdrawn", "admitted"]
