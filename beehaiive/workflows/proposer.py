"""Claude's proposed change to a workflow, which you review before it is saved.

Claude Code edits a draft of the workflow's file in a copy of its pack, so it
reads the pack's commands, scripts and includes but cannot touch the pack.
Archon then checks the edited copy. Nothing here writes the workflow's file:
you take the proposal into the editor, and the editor's own save writes it.

One proposal runs at a time, always in the same folder, so every proposal's
Claude Code transcript lands in one project folder that the Sessions pages
read. A proposal runs in a thread of its own and outlives the request that
started it, so the page asks for its state until it ends.
"""

from __future__ import annotations

import contextlib
import json
import os
import shutil
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol

from ..archon.cli import ArchonCliError, CliResult
from ..records import Record, as_dict, get_str
from .drafts import changed_besides, draft_copy

# ASSUMPTION: a proposal can wait out a pace-gate hold of several minutes, so
# it gets far longer than a check; you can cancel it sooner.
TIMEOUT = 20 * 60.0
# How long a proposal's Archon check waits for another check to end.
CHECK_WAIT = 150.0

# The only tools Claude gets: it reads the pack and edits the draft. The
# restricted mode removes shell and web tools and keeps the file tools inside
# the copy; --settings brings back the user's hooks, the pace gate among
# them, which restricted mode would otherwise skip.
_FIXED_ARGS = (
    "-p",
    "--output-format",
    "json",
    "--restricted",
    "--strict-mcp-config",
    "--tools",
    "Read,Edit,Write,Glob,Grep",
    "--permission-mode",
    "acceptEdits",
)


class Running(Protocol):
    def wait(self, timeout: float) -> CliResult: ...

    def kill(self) -> None: ...


# Starts a process with these arguments in this folder, writes `stdin` to it
# and returns at once.
Launch = Callable[[Sequence[str], Path, str, Mapping[str, str]], Running]
# Archon's check of the workflow named `name` with `more` arguments.
Check = Callable[[str, list[str]], Record]


class _Process:
    def __init__(
        self, args: Sequence[str], cwd: Path, stdin: str, env: Mapping[str, str]
    ) -> None:
        self._stdin = stdin
        try:
            self._process = subprocess.Popen(
                list(args),
                cwd=cwd,
                env=dict(env),
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError as error:
            raise ArchonCliError(f"{args[0]} could not start.") from error

    def wait(self, timeout: float) -> CliResult:
        try:
            out, err = self._process.communicate(self._stdin, timeout=timeout)
        except subprocess.TimeoutExpired as error:
            self.kill()
            self._process.communicate()
            raise ArchonCliError(
                f"Claude did not finish in {timeout / 60:.0f} minutes."
            ) from error
        return CliResult(self._process.returncode, out or "", err or "")

    def kill(self) -> None:
        if self._process.poll() is not None:
            return
        if sys.platform == "win32":
            # Popen.kill ends claude.exe alone, and the hooks it started, such
            # as a pace gate hold, would run on; /T ends them too. When taskkill
            # cannot run, Popen.kill below still ends Claude itself.
            with contextlib.suppress(OSError, subprocess.SubprocessError):
                subprocess.run(
                    ["taskkill", "/T", "/F", "/PID", str(self._process.pid)],
                    capture_output=True,
                    timeout=30,
                    check=False,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
        self._process.kill()


def default_folder() -> Path:
    """Where a proposal's copy of the pack goes while Claude works on it."""
    # ASSUMPTION: like the trigger pause file, this belongs to the user, not to
    # one checkout. One fixed folder keeps every proposal's transcript in one
    # Claude Code project.
    base = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
    return Path(base) / "BeeHAIve" / "workflow-proposal"


def start_process(
    args: Sequence[str], cwd: Path, stdin: str, env: Mapping[str, str]
) -> Running:
    return _Process(args, cwd, stdin, env)


def child_env(environ: Mapping[str, str]) -> dict[str, str]:
    """The environment for Claude Code: this one without the variables a
    running Claude Code session sets for its own children, so the proposal
    starts as a session of its own even when BeeHAIve runs inside one."""
    # ASSUMPTION: only CLAUDE_CONFIG_DIR among the CLAUDE* variables is
    # something a person sets; the rest belong to a host session.
    return {
        k: v
        for k, v in environ.items()
        if not k.startswith("CLAUDE") or k == "CLAUDE_CONFIG_DIR"
    }


def prompt(file: str, instruction: str) -> str:
    return (
        "You are editing an Archon workflow file. It is "
        f"{file} in the current folder, which is a copy of the workflow's "
        "pack: the commands, scripts and other workflows it uses are here "
        "too, so read them as you need. Change only that file.\n\n"
        f"The person asked for this change:\n\n{instruction}\n\n"
        "When you are done, explain in a few plain sentences what you changed "
        "and why, for the person who reviews your change before it is saved."
    )


@dataclass
class Proposal:
    id: str
    workflow: str
    instruction: str
    # The text Claude started from, which the page diffs the proposal against.
    sent: str
    started: float
    state: str = "running"
    proposed: str | None = None
    explanation: str = ""
    cost: float | None = None
    session: str | None = None
    # Files besides the workflow's that Claude changed; none of them is kept.
    others: list[str] = field(default_factory=list[str])
    check: Record | None = None
    error: str | None = None
    ended: float | None = None
    running: Running | None = None

    def record(self, now: float) -> Record:
        return {
            "id": self.id,
            "workflow": self.workflow,
            "instruction": self.instruction,
            "sent": self.sent,
            "state": self.state,
            "seconds": round((self.ended or now) - self.started),
            "proposed": self.proposed,
            "explanation": self.explanation,
            "cost": self.cost,
            "session": self.session,
            "others": self.others,
            "check": self.check,
            "error": self.error,
        }


@dataclass(frozen=True)
class Job:
    """What one proposal works on."""

    workflow: str
    # The workflow's file, its pack, and the name Archon's check knows it by.
    path: Path
    pack: Path
    known_as: str
    instruction: str
    content: str
    check: Check


class Proposer:
    def __init__(
        self,
        folder: Path,
        settings_file: Path,
        *,
        binary: str = "claude",
        launch: Launch = start_process,
        environ: Mapping[str, str] | None = None,
        clock: Callable[[], float] = time.monotonic,
        spawn: Callable[[Callable[[], None]], None] | None = None,
    ) -> None:
        self.folder = folder
        self._settings_file = settings_file
        self._binary = binary
        self._launch = launch
        self._environ = environ
        self._clock = clock
        self._spawn = spawn or _in_thread
        self._lock = threading.Lock()
        self._latest: Proposal | None = None
        # True from a start until its work has left the shared folder, which
        # outlasts a cancel: the cancelled work still removes its copy.
        self._working = False

    def now(self) -> float:
        return self._clock()

    def latest(self, workflow: str) -> Proposal | None:
        with self._lock:
            found = self._latest
        return found if found is not None and found.workflow == workflow else None

    def start(self, job: Job) -> Proposal | None:
        """The new proposal, or None while another one is still running or
        still stopping."""
        with self._lock:
            if self._working:
                return None
            self._working = True
            proposal = Proposal(
                id=uuid.uuid4().hex,
                workflow=job.workflow,
                instruction=job.instruction,
                sent=job.content,
                started=self._clock(),
            )
            self._latest = proposal
        self._spawn(lambda: self._run(proposal, job))
        return proposal

    def drop(self, workflow: str) -> Proposal | None:
        """Cancel the workflow's running proposal, or forget its finished one."""
        with self._lock:
            found = self._latest
            if found is None or found.workflow != workflow:
                return None
            if found.state == "running":
                found.state = "cancelled"
                found.ended = self._clock()
                if found.running is not None:
                    found.running.kill()
            else:
                self._latest = None
        return found

    def _run(self, proposal: Proposal, job: Job) -> None:
        try:
            # Claude's copy leaves the pack's links out, because Claude may
            # write and a link would lead its edit out of the copy.
            with draft_copy(
                job.path, job.pack, job.content, self.folder, links=False
            ) as copy:
                self._propose(proposal, job, copy)
        except ArchonCliError as error:
            self._end(proposal, error=error.message)
        except OSError:
            self._end(proposal, error="BeeHAIve could not copy the pack for Claude.")
        except Exception:
            # A proposal that never ends would refuse every later one, so any
            # other failure ends it too, with BeeHAIve's own words.
            self._end(proposal, error="BeeHAIve failed while Claude worked.")
            raise
        finally:
            with self._lock:
                self._working = False

    def _propose(self, proposal: Proposal, job: Job, copy: Path) -> None:
        binary = shutil.which(self._binary) or self._binary
        args = [binary, *_FIXED_ARGS, "--settings", str(self._settings_file)]
        env = child_env(self._environ if self._environ is not None else os.environ)
        file = job.path.relative_to(job.pack)
        asked = prompt(file.as_posix(), job.instruction)
        running = self._launch(args, copy, asked, env)
        with self._lock:
            if proposal.state != "running":
                running.kill()
                return
            proposal.running = running
        result = running.wait(TIMEOUT)
        if proposal.state != "running":
            return
        said = _said(result)
        if isinstance(said, str):
            self._end(proposal, error=said)
            return
        target = copy / file
        if not target.is_file():
            self._end(proposal, error="Claude removed the workflow file.")
            return
        raw = target.read_bytes()
        # The editor holds text with LF line endings, so the proposal does too.
        proposed = raw.decode("utf-8", errors="replace").replace("\r\n", "\n")
        others = changed_besides(copy, job.pack, target)
        check = _checked(job, proposed) if proposed != job.content else None
        self._end(
            proposal,
            proposed=proposed,
            explanation=get_str(said, "result") or "",
            cost=_number(said.get("total_cost_usd")),
            session=get_str(said, "session_id") or None,
            others=others,
            check=check,
        )

    def _end(
        self,
        proposal: Proposal,
        *,
        error: str | None = None,
        proposed: str | None = None,
        explanation: str = "",
        cost: float | None = None,
        session: str | None = None,
        others: list[str] | None = None,
        check: Record | None = None,
    ) -> None:
        with self._lock:
            if proposal.state != "running":
                return
            proposal.state = "failed" if error else "done"
            proposal.error = error
            proposal.proposed = proposed
            proposal.explanation = explanation
            proposal.cost = cost
            proposal.session = session
            proposal.others = others or []
            proposal.check = check
            proposal.ended = self._clock()
            proposal.running = None


def _checked(job: Job, proposed: str) -> Record:
    """Archon's check of the proposal in a fresh copy of the pack, because only
    the workflow file is kept and Claude's other edits must not count."""
    try:
        with draft_copy(job.path, job.pack, proposed) as fresh:
            return job.check(job.known_as, ["--workflow-source", str(fresh)])
    except ArchonCliError as error:
        # The proposal is still worth reading without Archon's verdict.
        return {"valid": None, "issues": [], "error": error.message}
    except OSError:
        error = "BeeHAIve could not copy the pack for Archon's check."
        return {"valid": None, "issues": [], "error": error}


def _said(result: CliResult) -> Record | str:
    """Claude Code's JSON result, or what went wrong."""
    try:
        document = as_dict(json.loads(result.stdout))
    except ValueError:
        document = None
    if document is None:
        first = (result.stderr.strip() or result.stdout.strip()).splitlines()[:1]
        return (
            f"Claude stopped with no answer: {first[0]}"
            if first
            else (f"Claude stopped with no answer (exit code {result.code}).")
        )
    if document.get("is_error") is True or not result.ok:
        said = get_str(document, "result") or get_str(document, "subtype")
        return f"Claude could not finish: {said or 'no reason given'}."
    return document


def _number(value: object) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    return None


def _in_thread(work: Callable[[], None]) -> None:
    threading.Thread(target=work, name="workflow-proposal", daemon=True).start()
