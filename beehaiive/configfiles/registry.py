"""The project folders Claude Code has opened, read from its state file."""

from __future__ import annotations

import json
from pathlib import Path
from typing import NamedTuple

from ..records import as_dict
from .project import (
    Project,
    inside,
    memory_folder_name,
    project_id,
    project_label,
)

# ASSUMPTION: a project path with one of these parts is a throwaway checkout
# (a session worktree or a desktop-app scratch folder), not a project whose
# configuration the owner maintains.
TEMPORARY_PARTS = frozenset({".claude", "worktrees", "scratch-workspaces"})


class FileStamp(NamedTuple):
    """What changes when the state file does."""

    mtime_ns: int
    size: int


class ProjectRegistry:
    """The project folders Claude Code has opened, read from its state file.

    The state file is large and Claude Code rewrites it often, so the parsed
    list is kept until the file's size or modification time changes.
    """

    def __init__(self, state_file: Path, excluded: tuple[Path, ...]) -> None:
        self.state_file = state_file
        self.excluded = excluded
        self._stamp: FileStamp | None = None
        self._state: dict[str, object] = {}
        self._keys: list[str] = []
        self._projects: list[Project] = []

    def _forget(self) -> None:
        self._stamp = None
        self._state = {}
        self._keys = []
        self._projects = []

    def _load(self) -> None:
        try:
            stat = self.state_file.stat()
        except OSError:
            self._forget()
            return
        stamp = FileStamp(stat.st_mtime_ns, stat.st_size)
        if stamp == self._stamp:
            return
        try:
            loaded: object = json.loads(self.state_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            loaded = None
        self._state = as_dict(loaded) or {}
        projects = as_dict(self._state.get("projects")) or {}
        self._stamp = stamp
        self._keys = list(projects)
        self._projects = self._existing(self._keys)

    def _resolve(self, key: str) -> Path | None:
        """The real folder a state key names, unless it is not a kept project."""
        root = Path(key)
        if TEMPORARY_PARTS.intersection(part.lower() for part in root.parts):
            return None
        try:
            if not root.is_dir():
                return None
            root = root.resolve()
        except OSError:
            return None
        if any(inside(root, folder) for folder in self.excluded):
            return None
        return root

    def _existing(self, keys: list[str]) -> list[Project]:
        found: dict[str, Project] = {}
        for key in keys:
            root = self._resolve(key)
            if root is not None:
                ident = project_id(root)
                found.setdefault(ident, Project(ident, root, project_label(root)))
        # Two stable sorts: by label, with equal labels ordered by path.
        by_path = sorted(found.values(), key=lambda p: str(p.root))
        return sorted(by_path, key=lambda p: p.label.lower())

    def projects(self) -> list[Project]:
        self._load()
        return list(self._projects)

    def by_id(self, ident: str) -> Project | None:
        return next((p for p in self.projects() if p.id == ident), None)

    def memory_labels(self) -> dict[str, str]:
        """Each memory folder name Claude Code would use, mapped to its path."""
        self._load()
        return {memory_folder_name(key): key for key in self._keys}

    def state(self) -> dict[str, object]:
        """The parsed state file, for the few keys the page shows."""
        self._load()
        return self._state
