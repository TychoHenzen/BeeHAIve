"""One agent's transcript file, and the meta file Claude Code writes beside it."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from .activity import Agent
from .records import TranscriptTail, get_str, read_json_file


@dataclass
class AgentFile:
    agent: Agent
    tail: TranscriptTail
    meta_path: Path | None = None
    meta_loaded: bool = False

    def refresh(self) -> None:
        records = self.tail.read_new()
        if self.tail.was_reset:
            fresh = Agent(self.agent.id, self.agent.kind)
            fresh.agent_type = self.agent.agent_type
            fresh.description = self.agent.description
            fresh.parent_tool_use_id = self.agent.parent_tool_use_id
            self.agent = fresh
        for record in records:
            self.agent.apply(record)
        if self.meta_path is not None and not self.agent.finished:
            self._load_meta(self.meta_path)

    def _load_meta(self, path: Path) -> None:
        meta = read_json_file(path)
        if meta is None:
            return
        self.agent.agent_type = get_str(meta, "agentType") or self.agent.agent_type
        self.agent.description = get_str(meta, "description") or self.agent.description
        self.agent.parent_tool_use_id = (
            get_str(meta, "toolUseId") or self.agent.parent_tool_use_id
        )
        self.agent.finished = meta.get("finished") is True
        self.meta_loaded = True
