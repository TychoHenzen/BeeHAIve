from __future__ import annotations

from datetime import UTC, datetime, timedelta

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


DAY = 86_400
# Nine half-hourly queues 3m20s apart, at :03:01, :06:21 and so on, which is
# how the live queues fire. They leave no whole minute more than 99 seconds
# from one of them.
QUEUES = [
    task(f"Archon-queue-{n}", (at(9, 3, 1) + timedelta(seconds=200 * n)).isoformat())
    for n in range(9)
]


def place_dailies(queues: list[Record], count: int) -> list[datetime]:
    """Create `count` daily tasks one after another among the queues, as
    BeeHAIve does when several are switched on together."""
    rows = list(queues)
    starts: list[datetime] = []
    for n in range(count):
        start = first_start(f"Archon-daily-{n}", DAY, rows, NOW)
        rows.append(task(f"Archon-daily-{n}", start.isoformat(), DAY))
        starts.append(start)
    return starts


def hours_apart(first: datetime, second: datetime) -> float:
    apart = abs((first - second).total_seconds()) % DAY
    return min(apart, DAY - apart) / 3600


def test_the_queues_sit_where_the_live_ones_fire() -> None:
    offsets = sorted(c.offset % HALF_HOUR for c in cadences(QUEUES).values())

    assert offsets == [181 + 200 * n for n in range(9)]


def test_daily_tasks_among_the_queues_start_hours_apart() -> None:
    starts = place_dailies(QUEUES, 4)

    # Each takes a minute 99 seconds from the nearest queue, and the first is
    # the soonest of those. The rest go as far from the daily tasks before
    # them as they can: 12 hours, then 6 hours either side, soonest first.
    assert starts == [at(10, 8), at(22, 8), at(16, 8), at(10, 8) + timedelta(hours=18)]


def test_daily_tasks_start_hours_apart_however_the_queues_sit() -> None:
    queues = [row for n, row in enumerate(QUEUES) if n != 4]
    queues[0] = task("Archon-queue-0", "2026-12-01T09:02:47+00:00")
    starts = place_dailies(queues, 4)

    assert min(hours_apart(a, b) for a in starts for b in starts if a != b) >= 6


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
