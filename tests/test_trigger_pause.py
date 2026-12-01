"""A trigger pause for a safe restart: Pause records the tasks it turned off,
and Resume turns on only those."""

from __future__ import annotations

from pathlib import Path

from beehaiive.archon.pause import Pause
from tests.archon_fakes import ACTION, tasks_harness

PAUSE = "/api/archon/triggers/pause"
RESUME = "/api/archon/triggers/resume"
SWITCH = "/api/archon/triggers/schedules"
BINDINGS = "/api/archon/triggers/bindings"


def test_resume_turns_on_only_what_pause_turned_off(tmp_path: Path) -> None:
    states = {"Archon-a": "Ready", "Archon-off": "Disabled", "Archon-c": "Running"}
    harness, tasks = tasks_harness(tmp_path, states)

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
    harness, tasks = tasks_harness(tmp_path, {"Archon-a": "Ready"})
    seen: list[Pause | None] = []
    tasks.on_apply = lambda: seen.append(harness.pause.read())

    harness.client.post(PAUSE, headers=ACTION)

    (before,) = seen
    assert before is not None and before.names == ("a",)


def test_a_task_that_will_not_pause_is_named_and_left_out(tmp_path: Path) -> None:
    states = {"Archon-a": "Ready", "Archon-b": "Ready"}
    harness, tasks = tasks_harness(tmp_path, states)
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
    harness, tasks = tasks_harness(tmp_path, states, "keep", "other")
    harness.client.post(PAUSE, headers=ACTION)

    kept = harness.client.put(
        SWITCH, json={"names": ["keep"], "enabled": False}, headers=ACTION
    )

    # Keep off is a Disable, so it also reports what it withdrew.
    (row,) = kept.json()["results"]
    assert row["name"] == "keep" and row["state"] == "Disabled"
    assert harness.client.get(PAUSE).json()["names"] == ["other"]
    harness.client.post(RESUME, headers=ACTION)
    assert tasks.states == {"Archon-keep": "Disabled", "Archon-other": "Ready"}


def test_resume_does_not_recreate_a_task_removed_during_the_pause(
    tmp_path: Path,
) -> None:
    harness, tasks = tasks_harness(
        tmp_path, {"Archon-gone": "Ready", "Archon-b": "Ready"}
    )
    harness.client.post(PAUSE, headers=ACTION)
    del tasks.states["Archon-gone"]

    resumed = harness.client.post(RESUME, headers=ACTION).json()

    assert resumed["resumed"] == ["b"] and resumed["paused"] is False
    assert tasks.applied()[-1] == [("Archon-b", True)]
    assert "Archon-gone" not in tasks.states


def test_a_task_that_will_not_resume_stays_in_the_pause(tmp_path: Path) -> None:
    harness, tasks = tasks_harness(tmp_path, {"Archon-a": "Ready", "Archon-b": "Ready"})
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
    harness, tasks = tasks_harness(tmp_path, {"Archon-a": "Ready"}, "a", "b")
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
    harness, tasks = tasks_harness(tmp_path, {"Archon-a": "Disabled"})

    answer = harness.client.post(PAUSE, headers=ACTION).json()

    assert answer == {"paused": False, "names": [], "since": None, "failed": []}
    assert tasks.applied() == [] and not harness.pause.path.exists()


def test_a_record_that_does_not_parse_is_a_pause_resume_ends(tmp_path: Path) -> None:
    harness, tasks = tasks_harness(tmp_path, {"Archon-a": "Disabled"})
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
    harness, tasks = tasks_harness(tmp_path, {"Archon-a": "Disabled"})

    answer = harness.client.post(RESUME, headers=ACTION).json()

    assert answer == {
        "paused": False,
        "names": [],
        "since": None,
        "resumed": [],
        "failed": [],
    }
    assert tasks.calls == []
