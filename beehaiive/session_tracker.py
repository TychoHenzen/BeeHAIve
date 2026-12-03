"""One session's transcripts: its main thread and each subagent beside it.

The layout on disk is described in sessions.py.
"""

from __future__ import annotations

import threading
from dataclasses import dataclass, field
from pathlib import Path

from .activity import RECORD_MARKERS, Agent
from .agent_file import AgentFile
from .records import TranscriptTail


@dataclass
class SessionTracker:
    session_id: str
    main_path: Path
    main: AgentFile = field(init=False)
    subagents: dict[str, AgentFile] = field(default_factory=lambda: {})

    def __post_init__(self) -> None:
        self.main = AgentFile(
            Agent(self.session_id, "session"),
            TranscriptTail(self.main_path, RECORD_MARKERS),
        )

    @property
    def subagent_dir(self) -> Path:
        return self.main_path.with_suffix("") / "subagents"

    def refresh(self, lock: threading.Lock) -> None:
        """Read new records, taking the lock per file so readers never wait long."""
        with lock:
            self.main.refresh()
        directory = self.subagent_dir
        if not directory.is_dir():
            return
        # New files are shown only after the whole pass, so a reader never
        # sees a subagent whose launching parent has not been read yet.
        found: dict[str, AgentFile] = {}
        for path in directory.glob("agent-*.jsonl"):
            agent_id = path.stem.removeprefix("agent-")
            tracked = self.subagents.get(agent_id)
            if tracked is None:
                tracked = AgentFile(
                    Agent(agent_id, "subagent"),
                    TranscriptTail(path, RECORD_MARKERS),
                    path.with_suffix(".meta.json"),
                )
                tracked.refresh()
                found[agent_id] = tracked
                continue
            with lock:
                tracked.refresh()
        with lock:
            self.subagents.update(found)

    def agents(self) -> list[Agent]:
        return [self.main.agent, *(t.agent for t in self.subagents.values())]

    def unreadable(self) -> int:
        return self.main.tail.unreadable + sum(
            t.tail.unreadable for t in self.subagents.values()
        )
