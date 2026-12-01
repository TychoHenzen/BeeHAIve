"""A pause record that cannot be read still counts as a pause, and Pause and
Resume leave it as it is: it may be the only list of the tasks Resume has to
turn back on."""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.archon_fakes import ACTION, archon_harness, tasks_harness

PAUSE = "/api/archon/triggers/pause"
RESUME = "/api/archon/triggers/resume"
SWITCH = "/api/archon/triggers/schedules"

# None of these is a file BeeHAIve writes: a pause of no binding removes it.
UNPARSED = {
    "not-json": "{not json",
    "not-an-object": '["a"]',
    "no-names": '{"names": [], "since": null}',
    "no-valid-name": '{"names": ["bad name", 3], "since": null}',
}


@pytest.mark.parametrize("action", [PAUSE, RESUME])
@pytest.mark.parametrize("text", UNPARSED.values(), ids=UNPARSED.keys())
def test_a_record_that_does_not_parse_is_left_alone(
    tmp_path: Path, action: str, text: str
) -> None:
    states = {"Archon-a": "Ready", "Archon-b": "Disabled"}
    harness, tasks = tasks_harness(tmp_path, states)
    record = harness.pause.path
    record.parent.mkdir(parents=True)
    record.write_text(text, "utf-8")
    before = record.read_bytes()

    answer = harness.client.post(action, headers=ACTION)

    assert answer.status_code == 409
    error = answer.json()["error"]
    assert str(record) in error and "Repair the file" in error
    assert record.read_bytes() == before
    assert tasks.calls == [] and tasks.states == states


@pytest.mark.parametrize("action", [PAUSE, RESUME])
def test_a_record_that_cannot_be_read_is_left_alone(
    tmp_path: Path, action: str
) -> None:
    harness, tasks = tasks_harness(tmp_path, {"Archon-a": "Ready"})
    record = harness.pause.path
    # A folder where the record should be: reading it fails.
    record.mkdir(parents=True)

    answer = harness.client.post(action, headers=ACTION)

    assert answer.status_code == 409
    error = answer.json()["error"]
    assert str(record) in error and "Repair the file" in error
    assert record.is_dir() and not any(record.iterdir())
    assert tasks.calls == [] and tasks.states == {"Archon-a": "Ready"}


def test_a_record_that_cannot_be_read_still_counts_as_paused(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path)
    harness.pause.path.mkdir(parents=True)

    assert harness.client.get(PAUSE).json() == {
        "paused": True,
        "names": [],
        "since": None,
    }


def test_a_record_that_does_not_parse_still_blocks_switching_on(
    tmp_path: Path,
) -> None:
    harness, tasks = tasks_harness(tmp_path, {"Archon-a": "Disabled"}, "a")
    harness.pause.path.parent.mkdir(parents=True)
    harness.pause.path.write_text("{not json", "utf-8")

    shown = harness.client.get(PAUSE).json()
    enabled = harness.client.put(
        SWITCH, json={"names": ["a"], "enabled": True}, headers=ACTION
    )

    assert shown == {"paused": True, "names": [], "since": None}
    assert enabled.status_code == 409
    assert enabled.json()["error"].startswith("Triggers are paused")
    assert tasks.states == {"Archon-a": "Disabled"}
