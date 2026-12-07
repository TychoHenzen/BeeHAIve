from __future__ import annotations

from datetime import UTC, datetime

from beehaiive.archon.stagger import Cadence, cadences, first_start, whole_minutes
from beehaiive.records import Record

NOW = datetime(2026, 12, 7, 10, 0, 30, tzinfo=UTC)
HALF_HOUR = 1800


def task(name: str, start: str, interval: int = HALF_HOUR, **extra: object) -> Record:
    return {"name": name, "start": start, "intervalSeconds": interval} | extra


def at(hour: int, minute: int, second: int = 0) -> datetime:
    return datetime(2026, 12, 7, hour, minute, second, tzinfo=UTC)


def test_a_lone_task_starts_on_the_first_whole_minute_after_a_minute() -> None:
    assert first_start("Archon-a", HALF_HOUR, [], NOW) == at(10, 2)


def test_a_reinstalled_task_keeps_the_times_it_fired_at() -> None:
    # 18:10:46 at +01:00 is 17:10:46 UTC, which is 10:46 past a half hour.
    rows = [task("Archon-a", "2026-12-01T18:10:46+01:00")]

    assert first_start("Archon-a", HALF_HOUR, rows, NOW) == at(10, 10, 46)


def test_a_new_interval_gives_the_task_new_times() -> None:
    rows = [
        task("Archon-a", "2026-12-01T10:05:00+00:00", 3600),
        task("Archon-b", "2026-12-01T10:00:00+00:00"),
    ]

    # Its own old start no longer counts, so only b's :00 and :30 are taken.
    assert first_start("Archon-a", HALF_HOUR, rows, NOW) == at(10, 15)


def test_a_new_task_takes_the_middle_of_the_widest_gap() -> None:
    rows = [
        task("Archon-a", "2026-12-01T09:00:00+00:00"),
        # A paused task still counts, because Resume brings back its times.
        task("Archon-b", "2026-12-01T09:10:00+00:00", state="Disabled"),
    ]

    assert first_start("Archon-c", HALF_HOUR, rows, NOW) == at(10, 20)


def test_a_daily_task_takes_its_minute_from_a_half_hourly_one() -> None:
    rows = [task("Archon-daily", "2026-12-01T17:10:00+00:00", 86_400)]

    assert first_start("Archon-c", HALF_HOUR, rows, NOW) == at(10, 25)


def test_of_equally_far_times_the_soonest_wins() -> None:
    rows = [
        task("Archon-a", "2026-12-01T09:00:00+00:00"),
        task("Archon-b", "2026-12-01T09:15:00+00:00"),
    ]

    # :07, :08, :22 and :23 are each seven minutes from a or b. At 10:09:30
    # the soonest of them still a minute off is 10:22.
    assert first_start("Archon-c", HALF_HOUR, rows, at(10, 9, 30)) == at(10, 22)


def test_tasks_without_a_readable_cadence_are_left_out() -> None:
    rows: list[Record] = [
        {"name": "Archon-no-start", "intervalSeconds": HALF_HOUR},
        task("Archon-local", "2026-12-01T10:00:00"),
        task("Archon-garbled", "soon"),
        task("Archon-once", "2026-12-01T10:00:00+00:00", 0),
        {"start": "2026-12-01T10:00:00+00:00", "intervalSeconds": HALF_HOUR},
    ]

    assert cadences(rows) == {}
    assert first_start("Archon-a", HALF_HOUR, rows, NOW) == at(10, 2)


def test_intervals_round_up_to_whole_minutes_as_the_script_does() -> None:
    assert [whole_minutes(s) for s in (0, -5, 1, 60, 61)] == [0, 0, 60, 60, 120]
    assert first_start("Archon-a", 30, [], NOW) == at(10, 2)


def test_closest_approach_counts_the_nearer_way_round() -> None:
    half_hourly = Cadence(HALF_HOUR, 60)

    assert half_hourly.closest_approach(Cadence(HALF_HOUR, 1740)) == 120
    assert half_hourly.closest_approach(Cadence(86_400, 1800 * 7 + 600)) == 540
