"""What the pace gate would do right now, as the gate's own hook reports it.

The gate's policy (even pace, the front-loaded cap, the hold per model) lives
in pace_gate.py and keeps changing, so BeeHAIve never repeats it: it runs
the hook's status command with a fixed argument list and passes on only the
fields it knows, each checked for its type.
"""

from __future__ import annotations

import json
import math
import sys
from pathlib import Path

from ..archon.cli import ArchonCliError, Runner, run_process
from ..records import Record, as_dict, get_str

HOOK = ("hooks", "pace_gate.py")
TIMEOUT = 20.0
# A gate that holds nothing or cannot read its feed says only its state.
QUIET = frozenset({"off", "no-feed"})
PACING = frozenset({"no-lead", "ramping", "capped"})
PERCENTS = ("usedPercent", "evenPercent", "capPercent")
TIMES = ("updatedAt", "resetsAt")
DETAIL_CHARS = 200


def _number(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    number = float(value)
    return number if math.isfinite(number) and number >= 0 else None


def _holds(value: object) -> dict[str, float] | None:
    record = as_dict(value)
    if record is None:
        return None
    holds = {key: _number(seconds) for key, seconds in record.items()}
    if not holds or None in holds.values():
        return None
    return {key: seconds for key, seconds in holds.items() if seconds is not None}


def gate_reading(document: object) -> Record | None:
    """The fields of a `--status --json` document, or None when it is not one."""
    record = as_dict(document)
    state = get_str(record, "state")
    if record is None or state is None:
        return None
    if state in QUIET:
        return {"state": state}
    if state not in PACING:
        return None
    reading: Record = {"state": state}
    for key in (*PERCENTS, "holdMaxSeconds"):
        reading[key] = _number(record.get(key))
    for key in TIMES:
        reading[key] = get_str(record, key)
    reading["holdSeconds"] = _holds(record.get("holdSeconds"))
    return None if None in reading.values() else reading


def codex_gate_reading(document: object) -> Record | None:
    record = as_dict(document)
    if record is None or not isinstance(record.get("disabled"), bool):
        return None
    if record["disabled"]:
        return {"state": "off"}
    if "weekly" not in record:
        return None
    if record["weekly"] is None:
        return {"state": "no-feed"}
    weekly = as_dict(record["weekly"])
    if weekly is None:
        return None
    hold = _number(weekly.get("holdSeconds"))
    if hold is None:
        return None
    reading: Record = {"state": "pacing" if hold else "no-lead", "holdSeconds": hold}
    for key in PERCENTS:
        reading[key] = _number(weekly.get(key))
    reading["resetsAt"] = get_str(weekly, "resetsAt")
    return None if None in reading.values() else reading


def _unreadable(detail: str) -> Record:
    return {"state": "unreadable", "detail": detail[-DETAIL_CHARS:]}


class GateReader:
    def __init__(
        self,
        home: Path,
        runner: Runner = run_process,
        python: str | None = None,
        *,
        codex: bool = False,
    ) -> None:
        self.hook = home.joinpath(*HOOK)
        self._runner = runner
        self._python = python or sys.executable
        self._status_args = ["--status"] if codex else ["--status", "--json"]
        self._parse = codex_gate_reading if codex else gate_reading

    def read(self) -> Record:
        """The gate's reading, or {"state": "missing"} with no hook installed and
        {"state": "unreadable", "detail": ...} when the hook did not answer."""
        if not self.hook.is_file():
            return {"state": "missing"}
        # -I keeps PYTHON* settings and the user site out; -B writes no
        # bytecode next to the hook.
        args = [self._python, "-I", "-B", str(self.hook), *self._status_args]
        try:
            result = self._runner(args, None, TIMEOUT)
        except ArchonCliError as error:
            return _unreadable(error.message)
        if not result.ok:
            lines = result.output.splitlines()
            return _unreadable(lines[-1] if lines else f"exit code {result.code}")
        try:
            loaded: object = json.loads(result.stdout)
        except ValueError:
            return _unreadable("pace_gate.py did not print JSON.")
        reading = self._parse(loaded)
        if reading is None:
            return _unreadable("pace_gate.py printed a reading BeeHAIve does not know.")
        return reading
