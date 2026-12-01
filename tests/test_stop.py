"""Unscheduling or deleting a binding stops it: its Windows task stops firing,
and every start Archon still holds queued for it is withdrawn. On 2026-11-26
the CardCleaner refine binding was unscheduled with eight starts queued, and
the merge queue's fires kept starting them, one per fire."""

from __future__ import annotations

from pathlib import Path

from beehaiive.archon.cli import CliResult
from tests.archon_fakes import (
    ACTION,
    ArchonHarness,
    printed,
)
from tests.trigger_queue import (
    BINDING,
    NAME,
    OTHER,
    SCHEDULE,
    live_run,
    refused,
    with_queue,
)


def withdraws(harness: ArchonHarness) -> list[str]:
    return [
        call[3] for call in harness.runner.calls if call[1:3] == ["trigger", "withdraw"]
    ]


def test_unscheduling_withdraws_every_start_the_binding_queued(tmp_path: Path) -> None:
    # The incident: a live refine run, and a queued start for every fire since.
    harness, queue = with_queue(tmp_path)
    for _ in range(4):
        queue.add(NAME, "queued")
    queue.add(OTHER, "queued", resource="pbi:github.com/o/repo:merge")
    queue.add(NAME, "admitted")
    queue.runs = [live_run(NAME, "paused", "quota"), live_run(OTHER, "running")]

    answer = harness.client.delete(SCHEDULE, headers=ACTION)

    assert answer.status_code == 200
    reply = answer.json()
    assert reply["removed"] is True
    assert "queued" not in queue.statuses(NAME)
    assert queue.statuses(OTHER) == ["queued"]
    stop = reply["stop"]
    assert stop["stopped"] is True
    assert [s["requestId"] for s in stop["withdrawn"]] == [
        "req-0000",
        "req-0001",
        "req-0002",
        "req-0003",
    ]
    assert stop["withdrawn"][0]["receiptId"] == "rcpt-0000"
    assert stop["live"] == [
        {
            "id": "run-refine-queue-paused",
            "workflow": "pbi-refine-queue",
            "status": "paused",
            "pauseCause": "quota",
            "startedAt": "2026-11-26T09:00:00Z",
        }
    ]
    assert stop["moved"] == stop["failed"] == stop["warnings"] == []
    assert stop["error"] is None
    task_calls = harness.scheduler_runner.calls
    assert "Remove" in task_calls[-1] and f"Archon-{NAME}" in task_calls[-1]


def test_a_start_another_fire_drained_first_is_reported_not_failed(
    tmp_path: Path,
) -> None:
    harness, queue = with_queue(tmp_path)
    queue.add(NAME, "queued")
    queue.add(NAME, "queued")
    queue.add(NAME, "admitted")
    queue.drained.add("req-0001")

    stop = harness.client.delete(SCHEDULE, headers=ACTION).json()["stop"]

    assert stop["stopped"] is True
    assert [s["requestId"] for s in stop["withdrawn"]] == ["req-0000"]
    assert stop["moved"] == [
        {
            "requestId": "req-0001",
            "receiptId": "rcpt-0001",
            "receivedAt": queue.fires[1].received_at,
            "status": "admitted",
        }
    ]
    assert stop["failed"] == []


def test_a_start_that_will_not_go_is_reported_and_unscheduling_again_retries(
    tmp_path: Path,
) -> None:
    harness, queue = with_queue(tmp_path)
    queue.add(NAME, "queued")
    queue.add(NAME, "admitted")
    queue.stuck.add("req-0000")

    first = harness.client.delete(SCHEDULE, headers=ACTION).json()

    assert first["removed"] is True
    assert first["stop"]["stopped"] is False
    assert first["stop"]["failed"] == [
        {
            "requestId": "req-0000",
            "receiptId": "rcpt-0000",
            "receivedAt": queue.fires[0].received_at,
            "error": "Only untouched queued requests can be withdrawn.",
        }
    ]
    assert queue.statuses(NAME) == ["queued", "admitted"]

    # The task is gone now, so trying again only withdraws.
    queue.stuck.clear()
    harness.scheduler_runner.answers["-Action List"] = printed([])
    harness.scheduler_runner.calls.clear()
    second = harness.client.delete(SCHEDULE, headers=ACTION).json()

    assert second["removed"] is False
    assert second["stop"]["stopped"] is True
    assert queue.statuses(NAME) == ["withdrawn", "admitted"]
    assert not any("Remove" in call for call in harness.scheduler_runner.calls)


def test_a_task_that_will_not_go_withdraws_nothing(tmp_path: Path) -> None:
    harness, queue = with_queue(tmp_path)
    queue.add(NAME, "queued")
    harness.scheduler_runner.answers["-Action Remove"] = CliResult(
        1, "", "Access denied"
    )

    answer = harness.client.delete(SCHEDULE, headers=ACTION)

    assert answer.status_code == 502
    assert answer.json()["detail"] == "Access denied"
    assert queue.statuses(NAME) == ["queued"]
    assert harness.runner.calls == []


def test_unscheduling_says_when_archon_could_not_be_asked(tmp_path: Path) -> None:
    harness, _queue = with_queue(tmp_path)
    harness.runner.answers["trigger list"] = refused("database is locked")

    stop = harness.client.delete(SCHEDULE, headers=ACTION).json()["stop"]

    assert stop["stopped"] is False
    assert stop["error"] == (
        "BeeHAIve could not read this binding's fires from Archon, so it "
        "withdrew nothing: database is locked"
    )
    assert withdraws(harness) == []


def test_deleting_a_binding_withdraws_its_queued_starts_before_the_file_goes(
    tmp_path: Path,
) -> None:
    harness, queue = with_queue(tmp_path)
    queue.add(NAME, "queued")
    queue.add(NAME, "admitted")
    queue.runs = [live_run(NAME, "running")]

    answer = harness.client.delete(BINDING, headers=ACTION)

    assert answer.status_code == 200
    reply = answer.json()
    assert reply["deleted"] is True and reply["unscheduled"] is True
    assert [s["requestId"] for s in reply["stop"]["withdrawn"]] == ["req-0000"]
    assert [run["status"] for run in reply["stop"]["live"]] == ["running"]
    assert queue.statuses(NAME) == ["withdrawn", "admitted"]
    assert not (harness.home / "triggers" / f"{NAME}.json").exists()
    # The live runs are asked for in the binding's own folder, a git checkout.
    status_call = harness.runner.calls.index(
        next(
            call for call in harness.runner.calls if call[1:3] == ["workflow", "status"]
        )
    )
    assert harness.runner.cwds[status_call] == tmp_path


def test_a_delete_that_cannot_withdraw_keeps_the_file(tmp_path: Path) -> None:
    harness, queue = with_queue(tmp_path)
    queue.add(NAME, "queued")
    queue.add(NAME, "queued")
    queue.add(NAME, "admitted")
    queue.stuck.add("req-0001")

    answer = harness.client.delete(BINDING, headers=ACTION)

    assert answer.status_code == 502
    reply = answer.json()
    assert reply["error"] == (
        "1 queued start(s) of this binding could not be withdrawn. "
        "The binding file stays, so Delete can try again."
    )
    assert reply["detail"] == "Only untouched queued requests can be withdrawn."
    assert [s["requestId"] for s in reply["stop"]["withdrawn"]] == ["req-0000"]
    assert (harness.home / "triggers" / f"{NAME}.json").is_file()

    # Archon cannot be asked at all: the file stays as well.
    harness.runner.answers["trigger list"] = CliResult(1, "", "archon: no database")
    again = harness.client.delete(BINDING, headers=ACTION)

    assert again.status_code == 502
    assert again.json()["error"].startswith("BeeHAIve could not read this binding's")
    assert (harness.home / "triggers" / f"{NAME}.json").is_file()


def test_a_request_id_that_could_read_as_an_option_is_never_withdrawn(
    tmp_path: Path,
) -> None:
    harness, queue = with_queue(tmp_path)
    queue.add(NAME, "queued", request_id="--help")
    queue.add(NAME, "admitted")

    stop = harness.client.delete(SCHEDULE, headers=ACTION).json()["stop"]

    assert withdraws(harness) == []
    assert stop["failed"][0]["error"] == (
        "Archon did not give this queued start a request id."
    )


def test_live_runs_are_only_this_bindings_and_say_why_they_wait(
    tmp_path: Path,
) -> None:
    harness, queue = with_queue(tmp_path, scheduled=False)
    queue.runs = [
        live_run(NAME, "paused", "wait"),
        live_run(OTHER, "paused", "quota"),
        {"id": "hand-made", "status": "running", "metadata": {}},
    ]

    reply = harness.client.delete(SCHEDULE, headers=ACTION).json()

    assert reply["removed"] is False
    assert [(r["status"], r["pauseCause"]) for r in reply["stop"]["live"]] == [
        ("paused", "wait")
    ]


def test_live_runs_that_cannot_be_listed_leave_a_warning(tmp_path: Path) -> None:
    harness, _queue = with_queue(tmp_path)
    harness.runner.answers["workflow status"] = refused("Not in a git repository.")

    stop = harness.client.delete(SCHEDULE, headers=ACTION).json()["stop"]

    assert stop["stopped"] is True and stop["live"] is None
    assert stop["warnings"] == [
        "BeeHAIve could not list this binding's live runs: Not in a git repository."
    ]
