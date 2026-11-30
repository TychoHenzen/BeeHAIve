"""Where Claude Code keeps its configuration, and the projects it knows."""

from __future__ import annotations

import hashlib
import json
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

from ..records import as_dict

# Claude Code names a project's folder under ~/.claude/projects by replacing
# every character that is not a letter or digit with a dash.
UNSAFE_IN_FOLDER_NAME = re.compile(r"[^A-Za-z0-9]")
# ASSUMPTION: a project path with one of these parts is a throwaway checkout
# (a session worktree or a desktop-app scratch folder), not a project whose
# configuration the owner maintains.
TEMPORARY_PARTS = frozenset({".claude", "worktrees", "scratch-workspaces"})


def default_claude_home() -> Path:
    return Path.home() / ".claude"


@dataclass(frozen=True)
class ClaudeSettings:
    """Claude Code's configuration folder and the state file that goes with it."""

    home: Path
    state_file: Path

    @classmethod
    def from_values(cls, values: Mapping[str, str]) -> ClaudeSettings:
        raw = values.get("BEEHAIIVE_CLAUDE_HOME", "").strip()
        raw = raw or values.get("CLAUDE_CONFIG_DIR", "").strip()
        if not raw:
            return cls(default_claude_home(), Path.home() / ".claude.json")
        # A relocated configuration folder keeps .claude.json inside itself.
        home = Path(raw).expanduser()
        return cls(home, home / ".claude.json")


def inside(path: Path, folder: Path) -> bool:
    """Whether path is folder or lies under it, compared the way Windows does."""
    child = os.path.normcase(str(path))
    parent = os.path.normcase(str(folder)).rstrip("\\/")
    return child == parent or child.startswith(parent + os.sep)


def memory_folder_name(project_path: str) -> str:
    return UNSAFE_IN_FOLDER_NAME.sub("-", project_path)


@dataclass(frozen=True)
class Project:
    id: str
    root: Path
    label: str


def project_id(root: Path) -> str:
    key = os.path.normcase(str(root)).encode("utf-8")
    return hashlib.sha256(key).hexdigest()[:12]


def _label(root: Path) -> str:
    return root.name or str(root).rstrip("\\/")


class ProjectRegistry:
    """The project folders Claude Code has opened, read from its state file.

    The state file is large and Claude Code rewrites it often, so the parsed
    list is kept until the file's size or modification time changes.
    """

    def __init__(self, state_file: Path, excluded: tuple[Path, ...]) -> None:
        self.state_file = state_file
        self.excluded = excluded
        self._stamp: tuple[int, int] | None = None
        self._state: dict[str, object] = {}
        self._keys: list[str] = []
        self._projects: list[Project] = []

    def _load(self) -> None:
        try:
            stat = self.state_file.stat()
        except OSError:
            self._stamp, self._state, self._keys, self._projects = None, {}, [], []
            return
        stamp = (stat.st_mtime_ns, stat.st_size)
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

    def _existing(self, keys: list[str]) -> list[Project]:
        found: dict[str, Project] = {}
        for key in keys:
            root = Path(key)
            if TEMPORARY_PARTS.intersection(part.lower() for part in root.parts):
                continue
            try:
                if not root.is_dir():
                    continue
                root = root.resolve()
            except OSError:
                continue
            if any(inside(root, folder) for folder in self.excluded):
                continue
            ident = project_id(root)
            found.setdefault(ident, Project(ident, root, _label(root)))
        return sorted(found.values(), key=lambda p: (p.label.lower(), str(p.root)))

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
