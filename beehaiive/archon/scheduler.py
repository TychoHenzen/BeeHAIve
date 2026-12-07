"""The Windows tasks that fire Archon trigger bindings.

Archon installs schedules for bindings only on macOS, so on Windows a Task
Scheduler task named Archon-<binding> runs `archon trigger fire --config
<file>` on a timer.
"""

from __future__ import annotations

import base64
import csv
import json
import sys
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ..records import Record, as_dict, as_list, get_str
from .cli import ArchonCliError, Runner, run_process
from .stagger import first_start
from .triggers import check_name

TASK_PREFIX = "Archon-"
SCRIPT = Path(__file__).resolve().parent / "schedule.ps1"
# archon.exe (the CLI and each `trigger execute`) and archon-server-*.exe; a
# run's metadata.execution_owner names the one that runs it.
ARCHON_IMAGES = "IMAGENAME eq archon*"
# Windows caps a command line at 32,767 characters; Apply splits a longer list.
SPEC_LIMIT = 24_000


def task_name(binding_name: str) -> str:
    return TASK_PREFIX + check_name(binding_name)


@dataclass(frozen=True)
class TaskSwitch:
    """One binding's task to switch on or off. Switching on a binding that has
    no task creates one, which needs the folder and interval."""

    binding_name: str
    enabled: bool
    config: Path
    cwd: str = ""
    interval_seconds: int = 0

    def spec(self, start: datetime | None = None) -> Record:
        """The script's entry for this switch. `start` is the first start of
        a task the switch creates, and is left empty for any other switch."""
        return {
            "name": task_name(self.binding_name),
            "enabled": self.enabled,
            "config": str(self.config),
            "workingDirectory": self.cwd,
            "intervalSeconds": self.interval_seconds,
            "startAt": "" if start is None else start.isoformat(),
        }


def spec_batches(specs: Sequence[Record]) -> Iterator[tuple[list[Record], str]]:
    """The specs in batches, each with its base64 JSON argument, which is
    short enough for one command line."""
    batch: list[Record] = []
    for spec in specs:
        if batch and len(_encoded([*batch, spec])) > SPEC_LIMIT:
            yield batch, _encoded(batch)
            batch = []
        batch.append(spec)
    if batch:
        yield batch, _encoded(batch)


def _encoded(specs: Sequence[Record]) -> str:
    return base64.b64encode(json.dumps(specs).encode("utf-8")).decode("ascii")


def _refused(batch: Sequence[Record], error: ArchonCliError) -> list[Record]:
    """An error row for each task of a batch Task Scheduler would not run."""
    reason = f"{error.message} {error.detail}".strip()
    return [{"name": spec["name"], "error": reason} for spec in batch]


def _switch_result(row: Record) -> Record | None:
    """A script row as the binding's result, or None for a row that names no
    Archon- task."""
    name = get_str(row, "name")
    if name is None or not name.startswith(TASK_PREFIX):
        return None
    result: Record = {"name": name.removeprefix(TASK_PREFIX)}
    error = get_str(row, "error")
    if error is not None:
        return result | {"error": error}
    return result | {"state": get_str(row, "state") or "Unknown"}


class Scheduler:
    """The Windows side of trigger bindings: the Task Scheduler entries named
    Archon-<binding>, and which archon processes are alive to run what they fire.

    A fire starts a separate `archon trigger execute` process for its run and
    exits, so a task is back to Ready while its run goes on."""

    def __init__(
        self,
        binary: Path,
        runner: Runner = run_process,
        platform: str = sys.platform,
        shell: str = "powershell.exe",
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self.binary = binary
        self._runner = runner
        self.supported = platform == "win32"
        self._shell = shell
        self._clock = clock

    def _require_windows(self) -> None:
        if not self.supported:
            raise ArchonCliError("Scheduling from BeeHAIve works only on Windows.")

    def _script(self, *args: str) -> str:
        self._require_windows()
        command = [
            self._shell,
            "-NoProfile",
            "-NonInteractive",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(SCRIPT),
            *args,
        ]
        result = self._runner(command, None, 60.0)
        if not result.ok:
            raise ArchonCliError("Task Scheduler refused the change.", result.output)
        return result.stdout

    def _rows(self, *args: str) -> list[Record]:
        try:
            loaded: object = json.loads(self._script(*args) or "[]")
        except ValueError as error:
            raise ArchonCliError("Task Scheduler did not answer in JSON.") from error
        rows = [as_dict(row) for row in as_list(loaded)]
        return [row for row in rows if row is not None]

    def list(self) -> list[Record]:
        return self._rows("-Action", "List")

    def install(self, binding_name: str, config: Path, cwd: str, interval: int) -> None:
        """Create or replace the binding's task. A replaced task on the same
        interval keeps the times it fired at; see `stagger.first_start`."""
        name = task_name(binding_name)
        start = first_start(name, interval, self.list(), self._clock())
        self._script(
            "-Action",
            "Install",
            "-Name",
            name,
            "-Exe",
            str(self.binary),
            "-Config",
            str(config),
            "-WorkingDirectory",
            cwd,
            "-IntervalSeconds",
            str(interval),
            "-StartAt",
            start.isoformat(),
        )

    def remove(self, binding_name: str) -> None:
        self._script("-Action", "Remove", "-Name", task_name(binding_name))

    def switch(self, switches: Sequence[TaskSwitch]) -> list[Record]:
        """Each task's state afterwards ("Ready", "Disabled", "Absent", ...) or
        its error, by binding name. A batch starts PowerShell once, not per
        task. A batch Task Scheduler refuses gives each of its tasks that
        error, and the batches already run keep their results."""
        self._require_windows()
        rows: list[Record] = []
        for batch, spec in spec_batches(self._specs(switches)):
            try:
                rows += self._rows(
                    "-Action", "Apply", "-Exe", str(self.binary), "-Spec", spec
                )
            except ArchonCliError as error:
                rows += _refused(batch, error)
        return [result for row in rows if (result := _switch_result(row)) is not None]

    def _specs(self, switches: Sequence[TaskSwitch]) -> list[Record]:
        """Each switch's spec, with a first start for each task it creates.
        Only a switch on with an interval can create one, so Pause and Resume,
        which pass no interval, never list the tasks here."""
        if not any(item.enabled and item.interval_seconds for item in switches):
            return [item.spec() for item in switches]
        tasks = self.list()
        now = self._clock()
        specs: list[Record] = []
        for item in switches:
            name = task_name(item.binding_name)
            present = any(get_str(task, "name") == name for task in tasks)
            if not item.enabled or not item.interval_seconds or present:
                specs.append(item.spec())
                continue
            start = first_start(name, item.interval_seconds, tasks, now)
            # Counted as taken, so the next task created here starts elsewhere.
            tasks.append(
                {
                    "name": name,
                    "start": start.isoformat(),
                    "intervalSeconds": item.interval_seconds,
                }
            )
            specs.append(item.spec(start))
        return specs

    def archon_processes(self) -> list[int]:
        """The process ids of every archon program alive on this machine."""
        if not self.supported:
            raise ArchonCliError("Checking processes works only on Windows.")
        command = ["tasklist.exe", "/FI", ARCHON_IMAGES, "/FO", "CSV", "/NH"]
        result = self._runner(command, None, 30.0)
        if not result.ok:
            raise ArchonCliError("tasklist did not list processes.", result.output)
        # No match prints one INFO line, which has no id column.
        rows = csv.reader(result.stdout.splitlines())
        return [int(row[1]) for row in rows if len(row) > 1 and row[1].isdigit()]
