"""Stand-ins for Archon's server and CLI, so tests never touch the real install."""

from __future__ import annotations

import base64
import json
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import timedelta
from pathlib import Path
from typing import cast

import httpx2
from fastapi import FastAPI
from fastapi.testclient import TestClient

from beehaiive.app import create_app
from beehaiive.archon.cli import ArchonCli, ArchonCliError, CliResult
from beehaiive.archon.pause_record import PauseRecord
from beehaiive.archon.pipeline import PipelineReader
from beehaiive.archon.scheduler import Scheduler
from beehaiive.archon.settings import ArchonSettings
from beehaiive.config import CoreConfig
from beehaiive.configfiles.claude_settings import ClaudeSettings
from beehaiive.pace import PaceMonitor
from beehaiive.repos import RepoResolver
from beehaiive.sessions import SessionIndex

LOCAL = "http://127.0.0.1"
ACTION = {"X-BeeHAIve": "1"}

Handler = Callable[[httpx2.Request], httpx2.Response]


@dataclass
class FakeRunner:
    """Answers each command with the first scripted result whose key it contains.

    Without one, a `handler` answers when it returns a result, for a fake that
    keeps state between commands.
    """

    answers: dict[str, CliResult] = field(default_factory=dict[str, CliResult])
    calls: list[list[str]] = field(default_factory=list[list[str]])
    cwds: list[Path | None] = field(default_factory=list[Path | None])
    # Raised instead of answering, as run_process does when archon cannot start.
    error: ArchonCliError | None = None
    handler: Callable[[list[str]], CliResult | None] | None = None

    def __call__(
        self, args: Sequence[str], cwd: Path | None, _timeout: float
    ) -> CliResult:
        command = list(args)
        self.calls.append(command)
        self.cwds.append(cwd)
        if self.error is not None:
            raise self.error
        joined = " ".join(command)
        for key, result in self.answers.items():
            if key in joined:
                return result
        handled = self.handler(command) if self.handler is not None else None
        if handled is not None:
            return handled
        return CliResult(1, "", f"unexpected command: {joined}")


def printed(value: object) -> CliResult:
    return CliResult(0, json.dumps(value), "")


@dataclass
class FakeTasks:
    """Task Scheduler as schedule.ps1 answers List and Apply, over task states
    by name. Switching on a missing task creates it, as Set-ArchonTask does,
    and needs an interval of at least 60 seconds."""

    states: dict[str, str]
    # Task names whose every switch fails, as with access denied.
    refuse: set[str] = field(default_factory=set[str])
    # Called before each Apply, to see what was true when it began.
    on_apply: Callable[[], None] | None = None
    calls: list[list[str]] = field(default_factory=list[list[str]])

    def __call__(
        self, args: Sequence[str], _cwd: Path | None, _timeout: float
    ) -> CliResult:
        command = list(args)
        self.calls.append(command)
        action = command[command.index("-Action") + 1]
        if action == "List":
            return printed([{"name": n, "state": s} for n, s in self.states.items()])
        if action != "Apply":
            return CliResult(1, "", f"unexpected action: {action}")
        if self.on_apply is not None:
            self.on_apply()
        spec = command[command.index("-Spec") + 1]
        decoded: object = json.loads(base64.b64decode(spec))
        changes = cast(list[dict[str, object]], decoded)
        return printed([self._apply(change) for change in changes])

    def applied(self) -> list[list[tuple[object, object]]]:
        """Each Apply call's (task name, enabled) pairs."""
        calls = [call for call in self.calls if "Apply" in call]
        specs = [json.loads(base64.b64decode(c[c.index("-Spec") + 1])) for c in calls]
        return [[(s["name"], s["enabled"]) for s in spec] for spec in specs]

    def _apply(self, change: dict[str, object]) -> dict[str, object]:
        name = str(change["name"])
        if name in self.refuse:
            return {"name": name, "error": "Access is denied."}
        state = self.states.get(name)
        if change["enabled"] is True:
            if state is None:
                interval = change["intervalSeconds"]
                if not isinstance(interval, int) or interval < 60:
                    return {
                        "name": name,
                        "error": "IntervalSeconds must be at least 60",
                    }
                self.states[name] = "Ready"
            elif state == "Disabled":
                self.states[name] = "Ready"
        elif state is not None:
            self.states[name] = "Disabled"
        return {"name": name, "state": self.states.get(name, "Absent")}


def no_commands(_args: object) -> str | None:
    return None


def not_found(_request: httpx2.Request) -> httpx2.Response:
    return httpx2.Response(404, json={"error": "not here"})


@dataclass
class ArchonHarness:
    client: TestClient
    runner: FakeRunner
    scheduler_runner: FakeRunner
    pipeline_runner: FakeRunner
    home: Path
    seen: list[httpx2.Request]
    pause: PauseRecord
    # Answers the pace monitor's run of pace_gate.py in the Claude folder.
    pace_runner: FakeRunner
    claude_home: Path


def archon_harness(
    tmp_path: Path,
    handler: Handler = not_found,
    *,
    platform: str = "win32",
    clock: Callable[[], float] | None = None,
    claude: ClaudeSettings | None = None,
) -> ArchonHarness:
    home = tmp_path / "archon-home"
    home.mkdir()
    # The Config page reads Claude Code's folder; never let a test see the real one.
    claude_home = tmp_path / "claude-home"
    claude = claude or ClaudeSettings(claude_home, claude_home / ".claude.json")
    settings = ArchonSettings(
        home=home, url="http://archon.test", binary=home / "archon"
    )
    seen: list[httpx2.Request] = []

    def recorded(request: httpx2.Request) -> httpx2.Response:
        seen.append(request)
        return handler(request)

    runner = FakeRunner()
    scheduler_runner = FakeRunner()
    pipeline_runner = FakeRunner()
    pace_runner = FakeRunner()
    # Never the real %LOCALAPPDATA%: another checkout's pause would leak in.
    pause = PauseRecord(tmp_path / "state" / "trigger-pause.json")
    pipeline = PipelineReader(
        home, runner=pipeline_runner, node="node", clock=clock or time.monotonic
    )
    projects = tmp_path / "projects"
    projects.mkdir()
    index = SessionIndex(
        projects, timedelta(hours=1), resolver=RepoResolver(no_commands)
    )
    app = create_app(
        CoreConfig(projects, archon=settings, claude=claude),
        index,
        archon_http=httpx2.AsyncClient(
            transport=httpx2.MockTransport(recorded), base_url=settings.url
        ),
        archon_cli=ArchonCli(settings.binary, runner=runner),
        scheduler=Scheduler(
            settings.binary, runner=scheduler_runner, platform=platform
        ),
        pipeline=pipeline,
        pause_record=pause,
        pace=PaceMonitor(claude.home, runner=pace_runner, python="python"),
    )
    # No context manager: the lifespan would start the session index thread.
    client = TestClient(app, base_url=LOCAL)
    return ArchonHarness(
        client,
        runner,
        scheduler_runner,
        pipeline_runner,
        home,
        seen,
        pause,
        pace_runner,
        claude.home,
    )


# Where the binding `form` makes lives, as a route and as a file under home.
BINDING = "/api/archon/triggers/bindings/repo-build-queue"
BINDING_FILE = Path("triggers") / "repo-build-queue.json"


def form(cwd: Path, **changes: object) -> dict[str, object]:
    """A binding form the Triggers page would send, with `changes` applied."""
    base: dict[str, object] = {
        "name": "repo-build-queue",
        "workflow": "archon-build-queue",
        "cwd": str(cwd),
        "resource": "forge:github.com/o/repo:build",
        "hostId": "local",
        "runAsUserId": "u1",
        "intervalSeconds": 1800,
        "inputs": {"repo_host": "github.com"},
        "overlap": "skip",
        "capacity": 2,
        "isolation": "worktree",
    }
    return base | changes


# What stopping a binding reports when Archon holds nothing for it.
QUIET: dict[str, object] = {
    "stopped": True,
    "withdrawn": [],
    "moved": [],
    "failed": [],
    "live": [],
    "error": None,
    "warnings": [],
}
NO_RUNS = printed({"runs": [], "scopeFallback": False})


def with_binding(tmp_path: Path, platform: str = "win32") -> ArchonHarness:
    """A harness whose triggers folder holds the binding `form` makes, and an
    Archon that holds nothing for it."""
    harness = archon_harness(tmp_path, platform=platform)
    made = harness.client.post(
        "/api/archon/triggers/bindings", json=form(tmp_path), headers=ACTION
    )
    assert made.status_code == 200
    harness.runner.answers["trigger list"] = printed([])
    harness.runner.answers["workflow status"] = NO_RUNS
    return harness


def tasks_harness(
    tmp_path: Path, states: dict[str, str], *names: str
) -> tuple[ArchonHarness, FakeTasks]:
    """A harness whose Task Scheduler holds these tasks, with a binding file
    for each of `names`, each on its own resource."""
    harness = archon_harness(tmp_path)
    for name in names:
        resource = f"forge:github.com/o/repo:{name}"
        made = harness.client.post(
            "/api/archon/triggers/bindings",
            json=form(tmp_path, name=name, resource=resource, capacity=1, inputs={}),
            headers=ACTION,
        )
        assert made.status_code == 200
    tasks = FakeTasks(states)
    app = cast(FastAPI, harness.client.app)
    app.state.scheduler = Scheduler(Path("archon.exe"), runner=tasks, platform="win32")
    return harness, tasks
