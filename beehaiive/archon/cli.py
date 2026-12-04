"""Run the Archon command-line tool for the features its HTTP server lacks.

Archon's server exposes runs, attention and projects, but triggers, schedules,
state and isolation exist only in the CLI. Every call here passes a fixed
argument list, never a shell string, and the routes that use it accept only
validated names, so a browser cannot choose which command runs.
"""

from __future__ import annotations

import json
import re
import subprocess
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from ..records import as_dict, get_str

# A receipt, request or run id that becomes a command's argument. It starts
# with a letter or digit, so it can never read as an option.
ARCHON_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_:.-]{0,127}")


@dataclass(frozen=True)
class CliResult:
    code: int
    stdout: str
    stderr: str

    @property
    def ok(self) -> bool:
        return self.code == 0

    @property
    def output(self) -> str:
        return "\n".join(
            part for part in (self.stdout.strip(), self.stderr.strip()) if part
        )


Runner = Callable[[Sequence[str], Path | None, float], CliResult]


class ArchonCliError(RuntimeError):
    """A command that failed. `message` is written for the person, and `detail`
    is what the command printed. Neither holds an exception's own text."""

    def __init__(self, message: str, detail: str = "") -> None:
        super().__init__(message)
        self.message = message
        self.detail = detail


def run_process(args: Sequence[str], cwd: Path | None, timeout: float) -> CliResult:
    try:
        done = subprocess.run(
            list(args),
            cwd=cwd,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            stdin=subprocess.DEVNULL,
            # No console window flashes up on Windows; 0 elsewhere.
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            check=False,
        )
    except FileNotFoundError as error:
        raise ArchonCliError(f"{args[0]} was not found.") from error
    except subprocess.TimeoutExpired as error:
        raise ArchonCliError(
            f"{Path(args[0]).name} did not finish in {timeout:.0f}s."
        ) from error
    except OSError as error:
        # For example a program the user may not run, or a folder.
        raise ArchonCliError(
            f"{args[0]} could not start: {error.strerror or error}."
        ) from error
    return CliResult(done.returncode, done.stdout or "", done.stderr or "")


class ArchonCli:
    def __init__(
        self, binary: Path, runner: Runner = run_process, timeout: float = 60.0
    ) -> None:
        self.binary = binary
        self._runner = runner
        self._timeout = timeout

    def run(
        self, args: Sequence[str], cwd: Path | None = None, timeout: float | None = None
    ) -> CliResult:
        return self._runner([str(self.binary), *args], cwd, timeout or self._timeout)

    def json(self, args: Sequence[str], cwd: Path | None = None) -> object:
        """Run a command in Archon's --json mode and parse the document it prints.

        Archon prints notices such as "stripped 5 keys from .env" on stderr, so
        stdout holds only the document. In --json mode Archon reports a failure
        as {"ok": false, "error": ...}, and the exit code does not reliably
        agree: an unknown id exits 1, a bad --limit exits 0. So the document
        decides, and a nonzero exit counts only when the document does not say
        it failed.
        """
        result = self.run([*args, "--json"], cwd)
        command = f"archon {' '.join(args[:2])}"
        try:
            loaded: object = json.loads(result.stdout)
        except ValueError as error:
            # A command that fails before --json takes effect prints plain text.
            if not result.ok:
                said = _first_line(result) or f"{command} failed."
                raise ArchonCliError(said, result.output) from error
            raise ArchonCliError(
                f"{command} did not print JSON.", result.output
            ) from error
        document = as_dict(loaded)
        if document is not None and document.get("ok") is False:
            said = get_str(document, "error")
            raise ArchonCliError(said or f"{command} failed.", result.output)
        if not result.ok:
            raise ArchonCliError(
                f"{command} exited with code {result.code}.", result.output
            )
        return loaded


def _first_line(result: CliResult) -> str:
    for line in (result.stderr + "\n" + result.stdout).splitlines():
        text = line.strip()
        if text and not text.startswith("[archon] stripped"):
            return text
    return ""
