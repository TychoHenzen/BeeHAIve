"""A trigger pause for a safe restart: Pause records the tasks it turned off,
and Resume turns on only those."""

from __future__ import annotations

import json
from pathlib import Path
from typing import cast

import pytest
from fastapi import FastAPI

from beehaiive.archon.cli import CliResult
from beehaiive.archon.pause import Pause, PauseRecord, default_pause_path
from beehaiive.archon.scheduler import Scheduler
from tests.archon_fakes import ACTION, ArchonHarness, FakeTasks, archon_harness, printed

PAUSE = "/api/archon/triggers/pause"
RESUME = "/api/archon/triggers/resume"
SWITCH = "/api/archon/triggers/schedules"
BINDINGS = "/api/archon/triggers/bindings"


def binding(cwd: Path, name: str) -> dict[str, object]:
    return {
        "name": name,
        "workflow": "archon-build-queue",
        "cwd": str(cwd),
        "resource": f"forge:github.com/o/repo:{name}",
        "hostId": "local",
        "runAsUserId": "u1",
        "intervalSeconds": 1800,
        "inputs": {},
        "overlap": "skip",
        "capacity": 1,
        "isolation": "worktree",
    }


def harness_with(
    tmp_path: Path, states: dict[str, str], *names: str
) -> tuple[ArchonHarness, FakeTasks]:
    """A harness whose Task Scheduler holds these tasks, with a binding file
    for each of `names`."""
    harness = archon_harness(tmp_path)
    for name in names:
        made = harness.client.post(
            BINDINGS, json=binding(tmp_path, name), headers=ACTION
        )
        assert made.status_code == 200
    tasks = FakeTasks(states)
    app = cast(FastAPI, harness.client.app)
    app.state.scheduler = Scheduler(Path("archon.exe"), runner=tasks, platform="win32")
    return harness, tasks


def test_resume_turns_on_only_what_pause_turned_off(tmp_path: Path) -> None:
    states = {"Archon-a": "Ready", "Archon-off": "Disabled", "Archon-c": "Running"}
    harness, tasks = harness_with(tmp_path, states)

    paused = harness.client.post(PAUSE, headers=ACTION).json()

    assert paused["paused"] is True and paused["names"] == ["a", "c"]
    assert paused["failed"] == []
    assert set(tasks.states.values()) == {"Disabled"}
    assert harness.client.get(PAUSE).json()["names"] == ["a", "c"]

    resumed = harness.client.post(RESUME, headers=ACTION).json()

    assert resumed == {
        "paused": False,
        "names": [],
        "since": None,
        "resumed": ["a", "c"],
        "failed": [],
    }
    assert tasks.states == {
        "Archon-a": "Ready",
        "Archon-off": "Disabled",
        "Archon-c": "Ready",
    }
    assert harness.client.get(PAUSE).json() == {
        "paused": False,
        "names": [],
        "since": None,
    }
    assert not harness.pause.path.exists()


def test_the_record_is_written_before_any_task_switches(tmp_path: Path) -> None:
    harness, tasks = harness_with(tmp_path, {"Archon-a": "Ready"})
    seen: list[Pause | None] = []
    tasks.on_apply = lambda: seen.append(harness.pause.read())

    harness.client.post(PAUSE, headers=ACTION)

    (before,) = seen
    assert before is not None and before.names == ("a",)


def test_a_task_that_will_not_pause_is_named_and_left_out(tmp_path: Path) -> None:
    states = {"Archon-a": "Ready", "Archon-b": "Ready"}
    harness, tasks = harness_with(tmp_path, states)
    tasks.refuse = {"Archon-a"}

    first = harness.client.post(PAUSE, headers=ACTION).json()

    assert first["names"] == ["b"]
    assert first["failed"] == [{"name": "a", "error": "Access is denied."}]
    since = first["since"]

    # Pausing again catches it and keeps what the first pause held.
    tasks.refuse = set()
    second = harness.client.post(PAUSE, headers=ACTION).json()

    assert second["names"] == ["b", "a"] and second["since"] == since
    assert tasks.applied()[-1] == [("Archon-a", False)]


def test_a_binding_disabled_during_the_pause_stays_off(tmp_path: Path) -> None:
    states = {"Archon-keep": "Ready", "Archon-other": "Ready"}
    harness, tasks = harness_with(tmp_path, states, "keep", "other")
    harness.client.post(PAUSE, headers=ACTION)

    kept = harness.client.put(
        SWITCH, json={"names": ["keep"], "enabled": False}, headers=ACTION
    )

    assert kept.json() == {"results": [{"name": "keep", "state": "Disabled"}]}
    assert harness.client.get(PAUSE).json()["names"] == ["other"]
    harness.client.post(RESUME, headers=ACTION)
    assert tasks.states == {"Archon-keep": "Disabled", "Archon-other": "Ready"}


def test_resume_does_not_recreate_a_task_removed_during_the_pause(
    tmp_path: Path,
) -> None:
    harness, tasks = harness_with(
        tmp_path, {"Archon-gone": "Ready", "Archon-b": "Ready"}
    )
    harness.client.post(PAUSE, headers=ACTION)
    del tasks.states["Archon-gone"]

    resumed = harness.client.post(RESUME, headers=ACTION).json()

    assert resumed["resumed"] == ["b"] and resumed["paused"] is False
    assert tasks.applied()[-1] == [("Archon-b", True)]
    assert "Archon-gone" not in tasks.states


def test_a_task_that_will_not_resume_stays_in_the_pause(tmp_path: Path) -> None:
    harness, tasks = harness_with(tmp_path, {"Archon-a": "Ready", "Archon-b": "Ready"})
    harness.client.post(PAUSE, headers=ACTION)
    tasks.refuse = {"Archon-a"}

    resumed = harness.client.post(RESUME, headers=ACTION).json()

    assert resumed["paused"] is True and resumed["names"] == ["a"]
    assert resumed["resumed"] == ["b"]
    assert resumed["failed"] == [{"name": "a", "error": "Access is denied."}]

    tasks.refuse = set()
    again = harness.client.post(RESUME, headers=ACTION).json()

    assert again["paused"] is False and again["resumed"] == ["a"]
    assert tasks.states == {"Archon-a": "Ready", "Archon-b": "Ready"}


def test_while_paused_nothing_is_enabled_scheduled_or_fired(tmp_path: Path) -> None:
    harness, tasks = harness_with(tmp_path, {"Archon-a": "Ready"}, "a", "b")
    harness.client.post(PAUSE, headers=ACTION)
    calls = len(tasks.calls)

    enabled = harness.client.put(
        SWITCH, json={"names": ["a"], "enabled": True}, headers=ACTION
    )
    scheduled = harness.client.put(f"{BINDINGS}/b/schedule", headers=ACTION)
    fired = harness.client.post(f"{BINDINGS}/a/fire", headers=ACTION)

    refusal = "Triggers are paused for a restart. Resume them first."
    for answer in (enabled, scheduled, fired):
        assert answer.status_code == 409 and answer.json()["error"] == refusal
    assert len(tasks.calls) == calls
    assert not any("fire" in call for call in harness.runner.calls)


def test_a_pause_with_nothing_on_leaves_no_pause(tmp_path: Path) -> None:
    harness, tasks = harness_with(tmp_path, {"Archon-a": "Disabled"})

    answer = harness.client.post(PAUSE, headers=ACTION).json()

    assert answer == {"paused": False, "names": [], "since": None, "failed": []}
    assert tasks.applied() == [] and not harness.pause.path.exists()


def test_a_record_that_does_not_parse_is_a_pause_resume_ends(tmp_path: Path) -> None:
    harness, tasks = harness_with(tmp_path, {"Archon-a": "Disabled"})
    harness.pause.path.parent.mkdir(parents=True)
    harness.pause.path.write_text("{not json", "utf-8")

    assert harness.client.get(PAUSE).json() == {
        "paused": True,
        "names": [],
        "since": None,
    }

    resumed = harness.client.post(RESUME, headers=ACTION).json()

    assert resumed["paused"] is False and resumed["resumed"] == []
    assert tasks.states == {"Archon-a": "Disabled"}
    assert not harness.pause.path.exists()


def test_resume_without_a_pause_changes_nothing(tmp_path: Path) -> None:
    harness, tasks = harness_with(tmp_path, {"Archon-a": "Disabled"})

    answer = harness.client.post(RESUME, headers=ACTION).json()

    assert answer == {
        "paused": False,
        "names": [],
        "since": None,
        "resumed": [],
        "failed": [],
    }
    assert tasks.calls == []


def test_pause_without_the_action_header_is_refused(tmp_path: Path) -> None:
    harness, tasks = harness_with(tmp_path, {"Archon-a": "Ready"})

    assert harness.client.post(PAUSE).status_code == 403
    assert harness.client.post(RESUME).status_code == 403
    assert tasks.calls == [] and not harness.pause.path.exists()


def test_a_task_listing_that_fails_is_a_502_and_writes_nothing(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path)
    harness.scheduler_runner.answers["-Action List"] = CliResult(1, "", "denied")

    answer = harness.client.post(PAUSE, headers=ACTION)

    assert answer.status_code == 502
    assert answer.json() == {
        "error": "Task Scheduler refused the change.",
        "detail": "denied",
    }
    assert not harness.pause.path.exists()


def test_a_record_that_cannot_be_written_is_a_500(tmp_path: Path) -> None:
    harness, tasks = harness_with(tmp_path, {"Archon-a": "Ready"}, "a")
    # A file where the record's folder should be.
    harness.pause.path.parent.write_text("", "utf-8")

    paused = harness.client.post(PAUSE, headers=ACTION)

    assert paused.status_code == 500
    assert "pause record could not be written" in paused.json()["error"]
    assert tasks.states == {"Archon-a": "Ready"}


def test_keeping_a_binding_off_with_an_unwritable_record_is_a_500(
    tmp_path: Path,
) -> None:
    harness, _tasks = harness_with(tmp_path, {"Archon-a": "Ready"}, "a", "b")
    record = harness.pause.path
    record.parent.mkdir(parents=True)
    record.write_text(json.dumps({"names": ["a", "b"], "since": None}), "utf-8")
    # The new record is written beside the old one first; a folder there
    # makes that write fail.
    record.with_name(record.name + ".partial").mkdir()

    answer = harness.client.put(
        SWITCH, json={"names": ["a"], "enabled": False}, headers=ACTION
    )

    assert answer.status_code == 500
    assert harness.pause.read() == Pause(("a", "b"), None)


def test_the_default_record_lives_under_local_app_data(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("LOCALAPPDATA", str(Path("C:/Users/x/AppData/Local")))
    assert default_pause_path() == Path(
        "C:/Users/x/AppData/Local/BeeHAIve/trigger-pause.json"
    )
    monkeypatch.delenv("LOCALAPPDATA")
    assert default_pause_path().parts[-4:] == (
        "AppData",
        "Local",
        "BeeHAIve",
        "trigger-pause.json",
    )


def test_forgetting_outside_a_pause_writes_nothing(tmp_path: Path) -> None:
    record = PauseRecord(tmp_path / "pause.json")

    record.forget(["a"])
    assert not record.path.exists()

    record.write(Pause(("a",), "since"))
    record.forget(["other"])
    assert record.read() == Pause(("a",), "since")


def test_a_record_that_cannot_be_read_still_counts_as_paused(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path)
    harness.pause.path.mkdir(parents=True)

    assert harness.client.get(PAUSE).json() == {
        "paused": True,
        "names": [],
        "since": None,
    }


def test_a_task_scheduler_says_nothing_about_is_a_failure(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path)
    answers = harness.scheduler_runner.answers
    answers["-Action List"] = printed([{"name": "Archon-a", "state": "Ready"}])
    answers["-Action Apply"] = printed([])

    answer = harness.client.post(PAUSE, headers=ACTION).json()

    assert answer["paused"] is False
    assert answer["failed"] == [
        {"name": "a", "error": "Task Scheduler did not report on this task."}
    ]


def test_a_resume_that_cannot_write_the_record_is_a_500(tmp_path: Path) -> None:
    harness, tasks = harness_with(tmp_path, {"Archon-a": "Ready", "Archon-b": "Ready"})
    harness.client.post(PAUSE, headers=ACTION)
    tasks.refuse = {"Archon-a"}
    record = harness.pause.path
    record.with_name(record.name + ".partial").mkdir()

    answer = harness.client.post(RESUME, headers=ACTION)

    assert answer.status_code == 500
    assert tasks.states["Archon-b"] == "Ready"


def test_a_resume_whose_listing_fails_is_a_502_and_keeps_the_pause(
    tmp_path: Path,
) -> None:
    harness = archon_harness(tmp_path)
    harness.pause.write(Pause(("a",), "since"))
    harness.scheduler_runner.answers["-Action List"] = CliResult(1, "", "denied")

    answer = harness.client.post(RESUME, headers=ACTION)

    assert answer.status_code == 502
    assert harness.pause.read() == Pause(("a",), "since")
