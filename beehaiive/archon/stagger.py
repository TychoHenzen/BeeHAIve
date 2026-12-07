"""When a binding's Windows task first fires, so that tasks do not start together.

Task Scheduler repeats a task on its interval counted from its first start, so
that first start fixes the times the task fires for as long as it exists.
A task reinstalled on the same interval keeps those times. A new task, or one
whose interval changed, gets the times furthest from every other Archon- task.
Paused tasks count too, because Resume switches them back on at their old
times.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from math import gcd

from ..records import Record, get_int, get_str, parse_time

# The first start is at least this far off, so it never passes while the task
# is still being registered.
LEAD = timedelta(minutes=1)
MINUTE = 60


@dataclass(frozen=True)
class Cadence:
    """When a task fires: every `interval` seconds, at each moment whose Unix
    time leaves `offset` over when divided by the interval."""

    interval: int
    offset: int

    def closest_approach(self, other: Cadence) -> int:
        """The fewest seconds between a fire of this task and one of the other.
        Two cadences meet on every multiple of their intervals' common
        divisor, so a daily task at 18:10 sits at :10 for a half-hourly one."""
        common = gcd(self.interval, other.interval)
        apart = (self.offset - other.offset) % common
        return min(apart, common - apart)


def cadences(rows: Iterable[Record]) -> dict[str, Cadence]:
    """The cadence of each listed task that repeats, by task name."""
    found: dict[str, Cadence] = {}
    for row in rows:
        name = get_str(row, "name")
        # ASSUMPTION: a start with no offset is one BeeHAIve did not write, so
        # it is left out rather than read in some guessed time zone.
        start = parse_time(get_str(row, "start"))
        interval = whole_minutes(get_int(row, "intervalSeconds"))
        if name is not None and start is not None and interval > 0:
            found[name] = Cadence(interval, _unix(start) % interval)
    return found


def first_start(
    task: str, interval_seconds: int, rows: Iterable[Record], now: datetime
) -> datetime:
    """When the task named `task` should first fire, given the listed tasks."""
    interval = max(whole_minutes(interval_seconds), MINUTE)
    others = cadences(rows)
    own = others.pop(task, None)
    earliest = _unix(now + LEAD)
    if own is not None and own.interval == interval:
        offset = own.offset
    else:
        offset = _furthest_offset(interval, list(others.values()), earliest)
    return datetime.fromtimestamp(earliest + (offset - earliest) % interval, UTC)


def whole_minutes(seconds: int) -> int:
    """The interval schedule.ps1 gives the task: rounded up to whole minutes."""
    return -(-seconds // MINUTE) * MINUTE if seconds > 0 else 0


def _furthest_offset(interval: int, taken: list[Cadence], earliest: int) -> int:
    """The whole-minute offset whose fires come furthest from every taken
    cadence's, and of several equally far, the one that starts soonest.

    Offsets are compared on how close their nearest taken cadence comes, then
    on how close the second nearest comes, and so on. Comparing on the nearest
    alone is not enough, because half-hourly tasks a few minutes apart leave
    every minute of a daily task about as close to one of them. The daily
    tasks would then all take the soonest of those minutes and start minutes
    apart, where comparing further keeps them hours apart."""

    def rank(offset: int) -> tuple[tuple[int, ...], int]:
        mine = Cadence(interval, offset)
        apart = tuple(sorted(mine.closest_approach(other) for other in taken))
        return apart, -((offset - earliest) % interval)

    return max(range(0, interval, MINUTE), key=rank)


def _unix(moment: datetime) -> int:
    return int(moment.timestamp())
