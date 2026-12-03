"""Stands in for git and gh, and records which of them a test made run."""

from __future__ import annotations

import json
from collections.abc import Sequence

PROJECTS = json.dumps([{"number": 10, "title": "R", "state": "open"}])


class Runner:
    def __init__(self) -> None:
        self.calls: list[str] = []

    def __call__(self, args: Sequence[str]) -> str | None:
        self.calls.append(args[0])
        if args[0] == "git":
            return "https://github.com/o/r.git\n"
        if "projectsV2" in " ".join(args):
            return PROJECTS
        return "405\n"
