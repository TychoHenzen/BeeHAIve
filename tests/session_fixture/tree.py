"""A projects folder laid out the way Claude Code writes one."""

from __future__ import annotations

import json
import os
from pathlib import Path

from beehaiive.records import Record
from tests.transcripts import at, write_jsonl

SESSION = "11111111-aaaa"


def touch(path: Path, seconds: float) -> None:
    stamp = at(seconds).timestamp()
    os.utime(path, (stamp, stamp))


class Tree:
    """A projects folder holding one session and its subagents."""

    def __init__(self, root: Path, session: str = SESSION) -> None:
        self.folder = root / "C--work-repo"
        self.main = self.folder / f"{session}.jsonl"
        self.subagents = self.folder / session / "subagents"

    def write_main(self, records: list[Record], mtime: float) -> None:
        write_jsonl(self.main, records)
        touch(self.main, mtime)

    def write_subagent(
        self, agent_id: str, records: list[Record], meta: Record | None = None
    ) -> Path:
        path = self.subagents / f"agent-{agent_id}.jsonl"
        write_jsonl(path, records)
        if meta is not None:
            meta_path = path.with_suffix(".meta.json")
            meta_path.write_text(json.dumps(meta), encoding="utf-8")
        return path
