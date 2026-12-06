"""How much the pace gate's holds slowed recent work, read from the gate's log.

pace_gate.py writes one line when a hold starts and one when it ends:

    2026-12-04T20:55:33Z hold-start session=pace-8cda548a82c58e3d73e979b9 delay=48s
    2026-12-04T20:56:21Z hold-end session=pace-8cda548a82c58e3d73e979b9 held=48s

A helper agent's lines end with ` agent=<id>`. A session's main thread and
each of its helpers wait on their own, so each (session, agent) pair is one
stream. Between the end of one of a stream's holds and the start of its next,
that stream was working: asking the model and running the next tool batch.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path

LINE = re.compile(
    r"(?P<at>\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ) (?P<event>hold-start|hold-end) "
    r"session=(?P<session>\S+) (?:delay|held)=(?P<seconds>\d+(?:\.\d+)?)s"
    r"(?: agent=(?P<agent>\S+))?\s*$"
)
# ASSUMPTION: half an hour holds many batches of every busy session, yet
# follows a change in the gate's hold within minutes.
WINDOW = timedelta(minutes=30)
# ASSUMPTION: a stream that went this long between two holds sat idle for
# part of it, for example a turn that ended and waited for its owner, so the
# gap does not count as work.
IDLE_GAP = timedelta(minutes=10)
# The hook's own timeout. A hold with no end that started longer ago than
# this lost its process, so it is left out.
HOLD_LIMIT = timedelta(minutes=10)
# The gate starts its log afresh past 1 MB, so this tail holds all of it.
TAIL_BYTES = 2_000_000

Span = tuple[datetime, datetime]


@dataclass(frozen=True)
class Recent:
    """The holds and the work between them in the window that ends now."""

    window: timedelta
    # Every stream's holds.
    held: timedelta
    # The holds of the streams whose work was measured, which is the part of
    # `held` that the slowdown compares with `worked`.
    measured_held: timedelta
    worked: timedelta
    # Of the time the streams with measured work spent, the share they spent
    # holding: measured_held / (measured_held + worked). Zero when nothing
    # held, None when something held but no stream showed any work yet.
    slowdown: float | None
    streams: int
    holding: int

    def record(self) -> dict[str, object]:
        return {
            "windowSeconds": self.window.total_seconds(),
            "heldSeconds": round(self.held.total_seconds()),
            "measuredHeldSeconds": round(self.measured_held.total_seconds()),
            "workedSeconds": round(self.worked.total_seconds()),
            "slowdown": None if self.slowdown is None else round(self.slowdown, 3),
            "streams": self.streams,
            "holding": self.holding,
        }


@dataclass
class _Stream:
    holds: list[Span] = field(default_factory=list[Span])
    # When the hold still waiting for its end line began.
    started: datetime | None = None


def _overlap(span: Span, window: Span) -> timedelta:
    start, end = max(span[0], window[0]), min(span[1], window[1])
    return max(end - start, timedelta(0))


def _streams(
    lines: Iterable[str], now: datetime
) -> tuple[dict[tuple[str, str], _Stream], int]:
    """Each stream's holds in log order, and how many streams hold right now.

    An end line says how long its hold lasted, so a finished hold needs no
    start line, which the log may have dropped when it started afresh. A
    start line matters only while its hold has not ended."""
    streams: dict[tuple[str, str], _Stream] = {}
    for line in lines:
        match = LINE.match(line)
        if match is None:
            continue
        at = datetime.strptime(match["at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
        stream = streams.setdefault((match["session"], match["agent"] or ""), _Stream())
        if match["event"] == "hold-start":
            # A start that follows a start lost its end with its process.
            stream.started = at
            continue
        stream.holds.append((at - timedelta(seconds=float(match["seconds"])), at))
        stream.started = None
    holding = 0
    for stream in streams.values():
        if stream.started is not None and now - stream.started <= HOLD_LIMIT:
            stream.holds.append((stream.started, max(stream.started, now)))
            holding += 1
    return streams, holding


def _work(stream: _Stream, helpers: list[Span], now: datetime) -> list[Span]:
    """The gaps a stream spent working: between two of its holds, and from
    its last hold to now.

    The gap since the last hold counts by the same IDLE_GAP rule as the
    others, because a hold in progress counts up to now as well, and leaving
    out the work in progress would make the slowdown read high.
    A main thread that launched helper agents waits for them, so a gap in
    which one of its helpers held is the helpers' time, which their own
    streams count."""
    if not stream.holds:
        return []
    ends = [end for _, end in stream.holds]
    starts = [start for start, _ in stream.holds[1:]] + [now]
    return [
        (end, start)
        for end, start in zip(ends, starts, strict=True)
        if timedelta(0) < start - end <= IDLE_GAP
        and not any(_overlap(h, (end, start)) for h in helpers)
    ]


def recent_holds(lines: Iterable[str], now: datetime) -> Recent:
    """Sum the holds and the work between them over the WINDOW ending at `now`."""
    window = (now - WINDOW, now)
    streams, holding = _streams(lines, now)
    helpers: dict[str, list[Span]] = {}
    for (session, agent), stream in streams.items():
        if agent:
            helpers.setdefault(session, []).extend(stream.holds)
    held = measured_held = worked = timedelta(0)
    active = 0
    for (session, agent), stream in streams.items():
        stream_held = sum((_overlap(h, window) for h in stream.holds), timedelta(0))
        gaps = _work(stream, [] if agent else helpers.get(session, []), now)
        stream_worked = sum((_overlap(g, window) for g in gaps), timedelta(0))
        if stream_held:
            active += 1
        held += stream_held
        if stream_worked:
            measured_held += stream_held
            worked += stream_worked
    if not held:
        slowdown: float | None = 0.0
    elif not worked:
        slowdown = None
    else:
        slowdown = measured_held / (measured_held + worked)
    return Recent(WINDOW, held, measured_held, worked, slowdown, active, holding)


def log_lines(path: Path) -> list[str]:
    """The log's lines, or none when there is no log yet."""
    try:
        with path.open("rb") as handle:
            handle.seek(0, 2)
            size = handle.tell()
            handle.seek(max(0, size - TAIL_BYTES))
            data = handle.read()
    except OSError:
        return []
    return data.decode("utf-8", "replace").splitlines()
