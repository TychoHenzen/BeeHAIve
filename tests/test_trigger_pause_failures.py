"""A trigger pause when Task Scheduler or the record file fails, and where
the record lives."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from beehaiive.archon.cli import CliResult
from beehaiive.archon.pause import Pause, PauseRecord, default_pause_path
from tests.archon_fakes import ACTION, archon_harness, printed, tasks_harness

PAUSE = "/api/archon/triggers/pause"
RESUME = "/api/archon/triggers/resume"
SWITCH = "/api/archon/triggers/schedules"


def test_pause_without_the_action_header_is_refused(tmp_path: Path) -> None:
    harness, tasks = tasks_harness(tmp_path, {"Archon-a": "Ready"})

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
    harness, tasks = tasks_harness(tmp_path, {"Archon-a": "Ready"}, "a")
    # A file where the record's folder should be.
    harness.pause.path.parent.write_text("", "utf-8")

    paused = harness.client.post(PAUSE, headers=ACTION)

    assert paused.status_code == 500
    assert "pause record could not be written" in paused.json()["error"]
    assert tasks.states == {"Archon-a": "Ready"}


def test_keeping_a_binding_off_with_an_unwritable_record_is_a_500(
    tmp_path: Path,
) -> None:
    harness, _tasks = tasks_harness(tmp_path, {"Archon-a": "Ready"}, "a", "b")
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
    harness, tasks = tasks_harness(tmp_path, {"Archon-a": "Ready", "Archon-b": "Ready"})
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
