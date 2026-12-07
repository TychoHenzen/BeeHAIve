from __future__ import annotations

import base64
import json
from collections.abc import Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

import pytest

from beehaiive.archon.cli import ArchonCliError, CliResult, Runner
from beehaiive.archon.scheduler import (
    SCRIPT,
    SPEC_LIMIT,
    Scheduler,
    TaskSwitch,
    task_name,
)
from tests.archon_fakes import FakeRunner, printed


def test_task_names_carry_the_archon_prefix() -> None:
    assert task_name("x-build-queue") == "Archon-x-build-queue"


def test_scheduler_lists_tasks_through_the_script() -> None:
    rows = [{"name": "Archon-a", "state": "Ready"}, "junk"]
    runner = FakeRunner({"-Action List": printed(rows)})
    scheduler = Scheduler(Path("archon.exe"), runner=runner, platform="win32")

    assert scheduler.list() == [{"name": "Archon-a", "state": "Ready"}]
    command = runner.calls[0]
    assert command[:6] == [
        "powershell.exe",
        "-NoProfile",
        "-NonInteractive",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
    ]
    assert command[6] == str(SCRIPT)


NOW = datetime(2026, 12, 7, 10, 0, 30, tzinfo=UTC)


def scheduler_at_now(runner: Runner) -> Scheduler:
    return Scheduler(
        Path("archon.exe"), runner=runner, platform="win32", clock=lambda: NOW
    )


def test_scheduler_install_and_remove_pass_fixed_arguments(tmp_path: Path) -> None:
    runner = FakeRunner(
        {
            "-Action List": printed([]),
            "-Action Install": CliResult(0, "installed", ""),
            "-Action Remove": CliResult(0, "removed", ""),
        }
    )
    scheduler = scheduler_at_now(runner)

    scheduler.install("a", tmp_path / "a.json", str(tmp_path), 1800)
    scheduler.remove("a")

    listing, install, remove = runner.calls
    assert listing[7:] == ["-Action", "List"]
    assert install[7:] == [
        "-Action",
        "Install",
        "-Name",
        "Archon-a",
        "-Exe",
        "archon.exe",
        "-Config",
        str(tmp_path / "a.json"),
        "-WorkingDirectory",
        str(tmp_path),
        "-IntervalSeconds",
        "1800",
        "-StartAt",
        "2026-12-07T10:02:00+00:00",
    ]
    assert remove[7:] == ["-Action", "Remove", "-Name", "Archon-a"]


def test_a_reinstall_keeps_the_task_s_times(tmp_path: Path) -> None:
    listed = [
        {
            "name": "Archon-a",
            "state": "Disabled",
            "start": "2026-12-01T18:10:46+01:00",
            "intervalSeconds": 1800,
        }
    ]
    runner = FakeRunner(
        {"-Action List": printed(listed), "-Action Install": CliResult(0, "", "")}
    )

    scheduler_at_now(runner).install("a", tmp_path / "a.json", str(tmp_path), 1800)

    install = runner.calls[-1]
    assert install[install.index("-StartAt") + 1] == "2026-12-07T10:10:46+00:00"


def test_scheduler_reports_a_refusal_and_bad_output() -> None:
    refused = Scheduler(
        Path("a"),
        runner=FakeRunner({"Remove": CliResult(1, "", "denied")}),
        platform="win32",
    )
    garbled = Scheduler(
        Path("a"),
        runner=FakeRunner({"List": CliResult(0, "<xml>", "")}),
        platform="win32",
    )

    with pytest.raises(ArchonCliError, match="refused") as caught:
        refused.remove("a")
    assert caught.value.detail == "denied"
    with pytest.raises(ArchonCliError, match="JSON"):
        garbled.list()


def test_scheduler_is_windows_only() -> None:
    runner = FakeRunner()
    scheduler = Scheduler(Path("a"), runner=runner, platform="linux")

    assert scheduler.supported is False
    with pytest.raises(ArchonCliError, match="only on Windows"):
        scheduler.list()
    with pytest.raises(ArchonCliError, match="only on Windows"):
        scheduler.switch([])
    with pytest.raises(ArchonCliError, match="only on Windows"):
        scheduler.archon_processes()
    assert runner.calls == []


def test_archon_processes_are_read_from_tasklist() -> None:
    listing = "\r\n".join(
        [
            '"archon.exe","31800","Console","1","11.328 K"',
            '"archon-server-windows-x64.exe","56616","Console","1","247.508 K"',
            "",
        ]
    )
    runner = FakeRunner({"tasklist": CliResult(0, listing, "")})
    scheduler = Scheduler(Path("archon.exe"), runner=runner, platform="win32")

    assert scheduler.archon_processes() == [31800, 56616]
    assert runner.calls == [
        ["tasklist.exe", "/FI", "IMAGENAME eq archon*", "/FO", "CSV", "/NH"]
    ]


def test_no_archon_process_is_an_empty_list() -> None:
    info = "INFO: No tasks are running which match the specified criteria."
    runner = FakeRunner({"tasklist": CliResult(0, info, "")})
    scheduler = Scheduler(Path("archon.exe"), runner=runner, platform="win32")

    assert scheduler.archon_processes() == []


def test_a_failed_tasklist_is_an_error() -> None:
    runner = FakeRunner({"tasklist": CliResult(1, "", "ERROR: access denied")})
    scheduler = Scheduler(Path("archon.exe"), runner=runner, platform="win32")

    with pytest.raises(ArchonCliError, match="tasklist") as caught:
        scheduler.archon_processes()
    assert caught.value.detail == "ERROR: access denied"


def sent_specs(call: list[str]) -> list[object]:
    """The task switches one Apply call carried, decoded from its -Spec."""
    spec = call[call.index("-Spec") + 1]
    decoded: object = json.loads(base64.b64decode(spec))
    assert isinstance(decoded, list)
    return cast(list[object], decoded)


def test_scheduler_switches_tasks_in_one_apply_call(tmp_path: Path) -> None:
    rows = [
        {"name": "Archon-a", "state": "Disabled"},
        {"name": "Archon-b", "error": "Access is denied."},
        {"name": "Archon-c"},
        {"name": "Other-d", "state": "Ready"},
        "junk",
    ]
    runner = FakeRunner({"-Action List": printed([]), "-Action Apply": printed(rows)})
    scheduler = scheduler_at_now(runner)

    results = scheduler.switch(
        [
            TaskSwitch("a", False, tmp_path / "a.json"),
            TaskSwitch("b", True, tmp_path / "b.json", str(tmp_path), 1800),
        ]
    )

    assert results == [
        {"name": "a", "state": "Disabled"},
        {"name": "b", "error": "Access is denied."},
        {"name": "c", "state": "Unknown"},
    ]
    _listing, call = runner.calls
    assert call[7:11] == ["-Action", "Apply", "-Exe", "archon.exe"]
    assert sent_specs(call) == [
        {
            "name": "Archon-a",
            "enabled": False,
            "config": str(tmp_path / "a.json"),
            "workingDirectory": "",
            "intervalSeconds": 0,
            "startAt": "",
        },
        {
            "name": "Archon-b",
            "enabled": True,
            "config": str(tmp_path / "b.json"),
            "workingDirectory": str(tmp_path),
            "intervalSeconds": 1800,
            "startAt": "2026-12-07T10:02:00+00:00",
        },
    ]


def test_tasks_created_together_start_apart(tmp_path: Path) -> None:
    listed = [
        {
            "name": "Archon-old",
            "state": "Ready",
            "start": "2026-12-01T09:00:00+00:00",
            "intervalSeconds": 1800,
        }
    ]
    runner = FakeRunner({"-Action List": printed(listed), "-Action Apply": printed([])})

    scheduler_at_now(runner).switch(
        [
            TaskSwitch(name, True, tmp_path / f"{name}.json", str(tmp_path), 1800)
            for name in ("old", "new", "newer")
        ]
    )

    specs = [cast(dict[str, object], spec) for spec in sent_specs(runner.calls[-1])]
    # The task that exists keeps its times; the two new ones split the rest.
    assert [spec["startAt"] for spec in specs] == [
        "",
        "2026-12-07T10:15:00+00:00",
        "2026-12-07T10:07:00+00:00",
    ]


def test_switching_tasks_without_an_interval_lists_nothing(tmp_path: Path) -> None:
    runner = FakeRunner({"-Action Apply": printed([])})

    scheduler_at_now(runner).switch([TaskSwitch("a", True, tmp_path / "a.json")])

    (call,) = runner.calls
    assert call[7:9] == ["-Action", "Apply"]


def deep_switches(count: int) -> list[TaskSwitch]:
    """Switches with long paths, so a few of them fill one command line."""
    folder = "C:\\" + "deep\\" * 40
    return [
        TaskSwitch(f"binding-{n}", True, Path(folder, f"binding-{n}.json"), folder, 60)
        for n in range(count)
    ]


def spec_names(call: list[str]) -> list[object]:
    return [cast(dict[str, object], spec)["name"] for spec in sent_specs(call)]


def applies(calls: list[list[str]]) -> list[list[str]]:
    return [call for call in calls if "Apply" in call]


def test_scheduler_splits_a_list_too_long_for_one_command_line() -> None:
    runner = FakeRunner({"-Action List": printed([]), "-Action Apply": printed([])})
    scheduler = Scheduler(Path("archon.exe"), runner=runner, platform="win32")
    switches = deep_switches(120)

    scheduler.switch(switches)

    calls = applies(runner.calls)
    assert len(calls) > 1
    assert all(len(call[call.index("-Spec") + 1]) <= SPEC_LIMIT for call in calls)
    names = [name for call in calls for name in spec_names(call)]
    assert names == [f"Archon-binding-{n}" for n in range(120)]


class FirstBatchOnly:
    """Lists no task, runs the first Apply call, answering Ready for each task
    it carried, and refuses every later one."""

    def __init__(self) -> None:
        self.calls: list[list[str]] = []

    def __call__(
        self, args: Sequence[str], _cwd: Path | None, _timeout: float
    ) -> CliResult:
        self.calls.append(list(args))
        if "List" in args:
            return printed([])
        if len(applies(self.calls)) > 1:
            return CliResult(1, "", "denied")
        return printed(
            [
                {"name": name, "state": "Ready"}
                for name in spec_names(applies(self.calls)[0])
            ]
        )


def test_a_refused_batch_names_its_bindings_and_keeps_earlier_results() -> None:
    runner = FirstBatchOnly()
    scheduler = Scheduler(Path("archon.exe"), runner=runner, platform="win32")

    results = scheduler.switch(deep_switches(120))

    # The refusal did not stop the batches after it.
    assert len(applies(runner.calls)) > 2
    first = applies(runner.calls)[0]
    ran = [str(name).removeprefix("Archon-") for name in spec_names(first)]
    assert [r for r in results if "state" in r] == [
        {"name": name, "state": "Ready"} for name in ran
    ]
    refused = [r for r in results if "state" not in r]
    assert [r["name"] for r in refused] == [
        f"binding-{n}" for n in range(len(ran), 120)
    ]
    assert {r["error"] for r in refused} == {
        "Task Scheduler refused the change. denied"
    }


def test_scheduler_switches_nothing_off_windows() -> None:
    runner = FakeRunner()
    scheduler = Scheduler(Path("a"), runner=runner, platform="linux")

    with pytest.raises(ArchonCliError, match="only on Windows"):
        scheduler.switch([TaskSwitch("a", False, Path("a.json"))])
    assert runner.calls == []
