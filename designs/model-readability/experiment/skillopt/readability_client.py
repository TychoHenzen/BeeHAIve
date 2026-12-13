"""Talk to readability_server.py from another Python environment.

The parser stack (spaCy with the transformer model) lives in the system
Python with extra library paths; SkillOpt lives in its own venv. The client
starts the server once and sends it one text at a time under a lock, so
rollout threads can share it.
"""

from __future__ import annotations

import json
import os
import subprocess
import threading
from pathlib import Path
from typing import Any

SERVER = Path(__file__).resolve().parent.parent / "readability_server.py"


class ReadabilityClient:
    def __init__(self, python: str, pythonpath: str, stats: str, nltk: str) -> None:
        env = dict(os.environ, PYTHONPATH=pythonpath, PYTHONIOENCODING="utf-8")
        self._proc = subprocess.Popen(
            [python, str(SERVER), "--stats", stats, "--nltk", nltk],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            env=env,
            cwd=str(SERVER.parent),
        )
        self._lock = threading.Lock()
        first = self._read()
        if not first.get("ready"):
            raise RuntimeError(f"readability server did not start: {first}")

    def _read(self) -> dict[str, Any]:
        assert self._proc.stdout is not None
        line = self._proc.stdout.readline()
        if not line:
            raise RuntimeError("readability server exited")
        return json.loads(line)

    def score(self, text: str) -> dict[str, Any]:
        with self._lock:
            assert self._proc.stdin is not None
            self._proc.stdin.write(json.dumps({"text": text}) + "\n")
            self._proc.stdin.flush()
            return self._read()

    def close(self) -> None:
        if self._proc.stdin:
            self._proc.stdin.close()
        self._proc.wait(timeout=30)
