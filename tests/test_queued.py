"""How a stop finds the starts a binding queued: it reads the binding's fires
newest first and stops at the newest one that got a run started."""

from __future__ import annotations

from pathlib import Path

from beehaiive.archon.cli import ArchonCli, ArchonCliError, CliResult
from beehaiive.archon.receipts import LIST_LIMIT
from beehaiive.archon.stop.queued import MAX_INSPECTS, find_queued, receipt_rows
from beehaiive.archon.stop.target import Target
from tests.archon_fakes import (
    ACTION,
    ArchonHarness,
    FakeRunner,
    printed,
)
from tests.trigger_queue import (
    NAME,
    OTHER,
    SCHEDULE,
    TriggerQueue,
    with_queue,
)


def inspected(harness: ArchonHarness) -> list[str]:
    """The receipts inspected, sorted: a chunk's inspects run on parallel
    threads, so the order they reach the runner differs from run to run."""
    return sorted(
        call[3] for call in harness.runner.calls if call[1:3] == ["trigger", "inspect"]
    )


def test_starts_queued_behind_skipped_fires_are_found(tmp_path: Path) -> None:
    # The binding went back from queue to skip, so its newer fires were
    # skipped behind the starts it queued before.
    harness, queue = with_queue(tmp_path)
    for _ in range(5):
        queue.add(NAME, "skipped")
    queue.add(NAME, "withdrawn")
    queue.add(NAME, None)
    for _ in range(3):
        queue.add(NAME, "queued")
    queue.add(NAME, "admitted")

    stop = harness.client.delete(SCHEDULE, headers=ACTION).json()["stop"]

    assert "queued" not in queue.statuses(NAME)
    assert len(stop["withdrawn"]) == 3
    assert stop["warnings"] == []


def test_the_walk_stops_at_the_newest_started_run(tmp_path: Path) -> None:
    harness, queue = with_queue(tmp_path)
    queue.add(NAME, "queued")
    queue.add(NAME, "admitted")
    for _ in range(20):
        queue.add(NAME, "admitted")

    stop = harness.client.delete(SCHEDULE, headers=ACTION).json()["stop"]

    # Archon is asked four at a time, and the first four hold the proof.
    assert inspected(harness) == [f"rcpt-{n:04d}" for n in range(4)]
    assert [s["requestId"] for s in stop["withdrawn"]] == ["req-0000"]
    assert stop["warnings"] == []


def test_a_binding_never_started_is_walked_to_the_end(tmp_path: Path) -> None:
    harness, queue = with_queue(tmp_path)
    queue.add(NAME, "queued")
    queue.add(NAME, None)

    stop = harness.client.delete(SCHEDULE, headers=ACTION).json()["stop"]

    assert len(stop["withdrawn"]) == 1 and stop["warnings"] == []


def test_a_walk_cut_short_says_older_starts_may_wait(tmp_path: Path) -> None:
    harness, queue = with_queue(tmp_path)
    for _ in range(MAX_INSPECTS + 5):
        queue.add(NAME, "skipped")

    stop = harness.client.delete(SCHEDULE, headers=ACTION).json()["stop"]

    assert len(inspected(harness)) == MAX_INSPECTS
    assert stop["warnings"] == [
        f"BeeHAIve read this binding's {MAX_INSPECTS} newest fires and none of "
        "them started a run, so it stopped there. A start queued before them "
        "may still be waiting."
    ]


def queue_cli() -> tuple[ArchonCli, FakeRunner, TriggerQueue]:
    runner = FakeRunner()
    queue = TriggerQueue()
    runner.handler = queue.answer
    return ArchonCli(Path("archon"), runner=runner), runner, queue


def test_an_unreadable_receipt_is_counted_and_the_rest_still_read() -> None:
    cli, runner, queue = queue_cli()
    queue.add(NAME, "queued")
    queue.add(NAME, "skipped")
    queue.add(OTHER, "admitted")
    runner.answers["trigger inspect rcpt-0001"] = CliResult(1, "", "gone")

    search = find_queued(cli, receipt_rows(cli), Target(NAME, NAME, None))

    assert [fire.request_id for fire in search.queued] == ["req-0000"]
    assert search.unread == 1 and search.complete is True
    assert "rcpt-0002" not in [call[3] for call in runner.calls if "inspect" in call]


def test_a_full_listing_may_hide_older_starts() -> None:
    # Archon lists at most LIST_LIMIT receipts, so with no started run to stop
    # at, older receipts of this binding may be missing from the listing.
    cli, runner, queue = queue_cli()
    queue.add(NAME, "skipped")
    others = [f"x-{n}" for n in range(LIST_LIMIT - 1)]
    rows = [{"id": receipt, "sourceInstanceId": OTHER} for receipt in others]
    rows.insert(0, {"id": "rcpt-0000", "sourceInstanceId": NAME})
    runner.answers["trigger list"] = printed(rows)

    search = find_queued(cli, receipt_rows(cli), Target(NAME, NAME, None))

    assert search.complete is False and search.inspected == 1


def test_a_listing_that_is_not_a_list_is_an_error() -> None:
    cli, runner, _queue = queue_cli()
    runner.answers["trigger list"] = printed({"rows": []})

    try:
        receipt_rows(cli)
    except ArchonCliError as error:
        assert error.message == "archon trigger list did not print a list of receipts."
    else:
        raise AssertionError("a listing that is not a list was accepted")


def test_a_full_listing_without_this_binding_says_it_was_not_looked_for(
    tmp_path: Path,
) -> None:
    harness, queue = with_queue(tmp_path)
    for _ in range(3):
        queue.add(OTHER, "admitted")
    rows = [
        {"id": f"rcpt-{n:04d}", "sourceInstanceId": OTHER} for n in range(LIST_LIMIT)
    ]
    harness.runner.answers["trigger list"] = printed(rows)

    stop = harness.client.delete(SCHEDULE, headers=ACTION).json()["stop"]

    assert stop["warnings"] == [
        f"None of Archon's newest {LIST_LIMIT} receipts is from this binding, "
        "so a start it queued before them was not looked for."
    ]
