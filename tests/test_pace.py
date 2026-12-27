from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from beehaiive.archon.cli import ArchonCliError, CliResult
from beehaiive.pace import PaceMonitor
from beehaiive.pace.gate import GateReader, codex_gate_reading, gate_reading
from beehaiive.pace.holds import HOLD_LIMIT, IDLE_GAP, WINDOW, log_lines, recent_holds
from tests.archon_fakes import FakeRunner, archon_harness, printed

NOW = datetime(2026, 12, 4, 21, 0, 0, tzinfo=UTC)

RAMPING: dict[str, object] = {
    "state": "ramping",
    "usedPercent": 37.0,
    "evenPercent": 28.72,
    "capPercent": 55.11,
    "updatedAt": "2026-12-04T20:55:57+00:00",
    "resetsAt": "2026-12-09T21:00:00+00:00",
    "holdMaxSeconds": 150.0,
    "holdSeconds": {"opus": 47.1, "fable": 47.1, "sonnet": 23.5, "haiku": 9.4},
}


def stamp(ago: timedelta) -> str:
    return (NOW - ago).strftime("%Y-%m-%dT%H:%M:%SZ")


def hold(
    began: timedelta, seconds: int, session: str = "pace-a", agent: str = ""
) -> list[str]:
    """The start and end lines of a hold that began `began` ago."""
    tail = f" agent={agent}" if agent else ""
    ended = began - timedelta(seconds=seconds)
    return [
        f"{stamp(began)} hold-start session={session} delay={seconds}s{tail}",
        f"{stamp(ended)} hold-end session={session} held={seconds}s{tail}",
    ]


def cycles(
    count: int, held: int, worked: int, session: str = "pace-a", agent: str = ""
) -> list[str]:
    """`count` holds of `held` seconds with `worked` seconds between them,
    the last ending one work gap before NOW."""
    lines: list[str] = []
    step = held + worked
    for n in range(count, 0, -1):
        lines += hold(timedelta(seconds=n * step), held, session, agent)
    return lines


def minutes(value: float) -> timedelta:
    return timedelta(minutes=value)


# How much the holds slowed the work between them


def test_slowdown_is_the_share_of_working_time_spent_holding() -> None:
    recent = recent_holds(cycles(10, held=48, worked=12), NOW)

    assert recent.held == timedelta(seconds=480)
    # Nine gaps between ten holds, and the work since the last one.
    assert recent.worked == timedelta(seconds=120)
    assert recent.slowdown == pytest.approx(480 / 600)
    assert (recent.streams, recent.holding) == (1, 0)


def test_each_session_and_helper_is_its_own_stream() -> None:
    # The helper belongs to another session, whose main thread is not waiting.
    lines = cycles(5, 40, 10) + cycles(5, 20, 20, session="pace-b", agent="helper")

    recent = recent_holds(sorted(lines), NOW)

    assert recent.streams == 2
    assert recent.held == timedelta(seconds=5 * 40 + 5 * 20)
    assert recent.worked == timedelta(seconds=5 * 10 + 5 * 20)


def test_a_long_gap_between_holds_is_idle_not_work() -> None:
    gap = IDLE_GAP + timedelta(seconds=1)
    lines = hold(gap + timedelta(seconds=60), 30) + hold(timedelta(seconds=30), 30)

    recent = recent_holds(lines, NOW)

    assert recent.held == timedelta(seconds=60)
    assert recent.worked == timedelta(0)
    # Something held, but no work between two holds was seen.
    assert recent.slowdown is None


def test_a_main_thread_waiting_on_its_helpers_is_not_working() -> None:
    main = hold(minutes(9), 30) + hold(minutes(1), 30)
    helper = cycles(3, 60, 30, agent="helper")
    lines = sorted(main + helper)

    recent = recent_holds(lines, NOW)

    # The main thread's eight-minute gap holds the helper's holds, so it does
    # not count. Its 30s since its last hold, when no helper held, does, as do
    # the helper's own three gaps.
    assert recent.worked == timedelta(seconds=30 + 3 * 30)


def test_a_hold_without_its_start_line_still_counts() -> None:
    # The gate starts its log afresh past 1 MB, which can drop a start line.
    lines = hold(minutes(2), 50)[1:] + hold(minutes(1), 50)

    recent = recent_holds(lines, NOW)

    assert recent.held == timedelta(seconds=100)
    assert recent.worked == timedelta(seconds=10 + 10)


def test_a_hold_in_progress_counts_up_to_now() -> None:
    lines = hold(minutes(2), 30) + hold(timedelta(seconds=40), 60)[:1]

    recent = recent_holds(lines, NOW)

    assert recent.holding == 1
    assert recent.held == timedelta(seconds=30 + 40)
    assert recent.worked == timedelta(seconds=50)


def test_a_start_whose_process_died_is_left_out() -> None:
    lost = HOLD_LIMIT + timedelta(seconds=1)
    lines = hold(lost, 60)[:1]

    recent = recent_holds(lines, NOW)

    assert (recent.holding, recent.held, recent.slowdown) == (0, timedelta(0), 0.0)


def test_only_the_window_counts() -> None:
    before = WINDOW + minutes(1)
    lines = hold(before + minutes(2), 60) + hold(before, 60) + cycles(2, 30, 30)

    recent = recent_holds(lines, NOW)

    assert recent.held == timedelta(seconds=60)
    assert recent.worked == timedelta(seconds=30 + 30)


def test_only_streams_with_measured_work_count_toward_the_slowdown() -> None:
    # Session b held once and then sat idle past IDLE_GAP, so none of its work
    # was seen, and its hold would only inflate the share.
    lines = cycles(3, 40, 20) + hold(IDLE_GAP + minutes(2), 60, session="pace-b")

    recent = recent_holds(lines, NOW)

    assert recent.held == timedelta(seconds=3 * 40 + 60)
    assert recent.measured_held == timedelta(seconds=3 * 40)
    assert recent.worked == timedelta(seconds=3 * 20)
    assert recent.slowdown == pytest.approx(120 / 180)


def test_no_holds_is_no_slowdown() -> None:
    recent = recent_holds(["not a hold line", "2026-12-04T20:00:00Z gate-error"], NOW)

    assert (recent.held, recent.slowdown, recent.streams) == (timedelta(0), 0.0, 0)


def test_log_lines_reads_a_missing_log_as_empty(tmp_path: Path) -> None:
    assert log_lines(tmp_path / "pace-gate.log") == []


# What the gate's hook reports


def test_gate_reading_keeps_the_known_fields() -> None:
    assert gate_reading(RAMPING | {"extra": "dropped"}) == RAMPING
    assert gate_reading({"state": "off", "usedPercent": 3}) == {"state": "off"}
    assert gate_reading({"state": "no-feed"}) == {"state": "no-feed"}


NO_HOLDS: dict[str, float] = {}
UNKNOWN_DOCUMENTS: list[object] = [
    None,
    [],
    {"state": "napping"},
    RAMPING | {"usedPercent": "37"},
    RAMPING | {"capPercent": float("nan")},
    RAMPING | {"holdMaxSeconds": True},
    RAMPING | {"resetsAt": None},
    RAMPING | {"holdSeconds": NO_HOLDS},
    RAMPING | {"holdSeconds": {"opus": -1}},
]


@pytest.mark.parametrize("document", UNKNOWN_DOCUMENTS)
def test_gate_reading_refuses_what_it_does_not_know(document: object) -> None:
    assert gate_reading(document) is None


def installed(tmp_path: Path, runner: FakeRunner) -> GateReader:
    reader = GateReader(tmp_path, runner, python="python")
    reader.hook.parent.mkdir(parents=True)
    reader.hook.write_text("# hook", "utf-8")
    return reader


def test_gate_runs_the_hook_status_with_a_fixed_argument_list(tmp_path: Path) -> None:
    runner = FakeRunner({"--status --json": printed(RAMPING)})

    reading = installed(tmp_path, runner).read()

    assert reading == RAMPING
    hook = str(tmp_path / "hooks" / "pace_gate.py")
    assert runner.calls == [["python", "-I", "-B", hook, "--status", "--json"]]


def test_gate_without_a_hook_runs_nothing(tmp_path: Path) -> None:
    runner = FakeRunner()

    assert GateReader(tmp_path, runner).read() == {"state": "missing"}
    assert runner.calls == []


@pytest.mark.parametrize(
    ("result", "detail"),
    [
        (CliResult(1, "", "Traceback\nNameError: oops"), "NameError: oops"),
        (CliResult(1, "", ""), "exit code 1"),
        (CliResult(0, "pace-gate: off", ""), "pace_gate.py did not print JSON."),
        (
            printed({"state": "napping"}),
            "pace_gate.py printed a reading BeeHAIve does not know.",
        ),
    ],
)
def test_gate_that_does_not_answer_is_unreadable(
    tmp_path: Path, result: CliResult, detail: str
) -> None:
    reader = installed(tmp_path, FakeRunner({"--status": result}))

    assert reader.read() == {"state": "unreadable", "detail": detail}


def test_gate_that_cannot_start_is_unreadable(tmp_path: Path) -> None:
    runner = FakeRunner(error=ArchonCliError("python was not found."))

    reading = installed(tmp_path, runner).read()

    assert reading == {"state": "unreadable", "detail": "python was not found."}


# The route


@pytest.mark.parametrize(
    ("document", "state"),
    [
        ({"disabled": True, "weekly": None}, "off"),
        ({"disabled": False, "weekly": None}, "no-feed"),
        ({"disabled": False}, None),
        ({"disabled": False, "weekly": {"holdSeconds": "30"}}, None),
        (
            {
                "disabled": False,
                "weekly": {
                    "holdSeconds": 0,
                    "usedPercent": 0,
                    "evenPercent": 10,
                    "capPercent": 30,
                    "resetsAt": "2026-12-09T21:00:00Z",
                },
            },
            "no-lead",
        ),
    ],
)
def test_codex_gate_states(document: object, state: str | None) -> None:
    reading = codex_gate_reading(document)
    assert (reading["state"] if reading is not None else None) == state


def test_pace_route_reports_the_gate_and_recent_holds(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path)
    harness.pace_runner.answers["--status --json"] = printed(RAMPING)
    weekly = {
        "usedPercent": 30,
        "evenPercent": 20,
        "capPercent": 50,
        "holdSeconds": 48,
        "resetsAt": "2026-12-09T21:00:00Z",
    }
    harness.pace_runner.answers["--status"] = printed(
        {"disabled": False, "weekly": weekly}
    )
    codex_hook = tmp_path / "codex" / "hooks" / "pace_gate.py"
    codex_hook.parent.mkdir(parents=True)
    codex_hook.write_text("# hook", "utf-8")
    hook = harness.claude_home / "hooks" / "pace_gate.py"
    hook.parent.mkdir(parents=True)
    hook.write_text("# hook", "utf-8")
    log = harness.claude_home / "hook-state" / "pace-gate.log"
    log.parent.mkdir(parents=True)
    now = datetime.now(UTC).replace(microsecond=0)
    lines = [
        f"{(now - timedelta(seconds=s)).strftime('%Y-%m-%dT%H:%M:%SZ')} {event}"
        for s, event in (
            # The last hold ended over IDLE_GAP ago, so the route's real clock
            # adds no work after it.
            (790, "hold-start session=pace-a delay=60s"),
            (730, "hold-end session=pace-a held=60s"),
            (710, "hold-start session=pace-a delay=40s"),
            (670, "hold-end session=pace-a held=40s"),
        )
    ]
    log.write_text("\n".join(lines) + "\n", "utf-8")

    response = harness.client.get("/api/pace")

    assert response.status_code == 200
    body = response.json()
    assert body["gate"] == RAMPING
    assert body["codex"] == {"gate": {"state": "pacing", **weekly}}
    assert harness.pace_runner.calls == [
        ["python", "-I", "-B", str(hook), "--status", "--json"],
        ["python", "-I", "-B", str(codex_hook), "--status"],
    ]
    assert body["recent"] == {
        "windowSeconds": WINDOW.total_seconds(),
        "heldSeconds": 100,
        "measuredHeldSeconds": 100,
        "workedSeconds": 20,
        "slowdown": round(100 / 120, 3),
        "streams": 1,
        "holding": 0,
    }


def test_pace_monitor_with_no_installed_hooks(tmp_path: Path) -> None:
    monitor = PaceMonitor(
        tmp_path, FakeRunner(), clock=lambda: NOW, codex_home=tmp_path / "codex"
    )

    assert monitor.read() == {
        "gate": {"state": "missing"},
        "codex": {"gate": {"state": "missing"}},
        "recent": {
            "windowSeconds": WINDOW.total_seconds(),
            "heldSeconds": 0,
            "measuredHeldSeconds": 0,
            "workedSeconds": 0,
            "slowdown": 0.0,
            "streams": 0,
            "holding": 0,
        },
    }
    assert monitor.log == tmp_path / "hook-state" / "pace-gate.log"
