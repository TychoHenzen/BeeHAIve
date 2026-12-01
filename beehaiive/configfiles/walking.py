"""Bounded directory walks that the Config tabs list from.

Each walk is bounded and stays inside a known folder: ~/.claude holds hundreds
of project folders and ~/.archon a large database and every run's worktree.
"""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

from .sources import SKIPPED_FOLDERS

WALK_LIMIT = 400
FOLDER_LIMIT = 4000


def walk(
    root: Path, folder: str, limit: int = WALK_LIMIT, name: str | None = None
) -> list[str]:
    """Relative paths of the files under root/folder, skipping tool folders.

    With name, only files called that count. At most limit files are kept and
    at most FOLDER_LIMIT folders opened; `cut` tells a caller whether the limit
    may have hidden files.
    """
    start = root.joinpath(*folder.split("/")) if folder else root
    found: list[str] = []
    pending = [(start, folder)]
    opened = 0
    while pending and len(found) < limit and opened < FOLDER_LIMIT:
        directory, relative = pending.pop()
        opened += 1
        try:
            items = list(os.scandir(directory))
        except OSError:
            continue
        for item in items:
            child = f"{relative}/{item.name}" if relative else item.name
            try:
                if item.is_dir(follow_symlinks=False):
                    if item.name not in SKIPPED_FOLDERS:
                        pending.append((Path(item.path), child))
                elif item.is_file() and (name is None or item.name == name):
                    found.append(child)
            except OSError:
                continue
    return sorted(found, key=str.lower)[:limit]


def cut(paths: Sequence[object], limit: int = WALK_LIMIT) -> str | None:
    """A group warning when a walk stopped at its limit."""
    if len(paths) < limit:
        return None
    return f"Only the first {limit} files are listed here."


def names(folder: Path, suffix: str = "") -> list[str]:
    """The file names directly in folder, sorted."""
    try:
        return sorted(
            (
                e.name
                for e in os.scandir(folder)
                if e.is_file() and e.name.endswith(suffix)
            ),
            key=str.lower,
        )
    except OSError:
        return []


def folders(folder: Path) -> list[str]:
    """The folder names directly in folder, sorted."""
    try:
        return sorted(
            (e.name for e in os.scandir(folder) if e.is_dir(follow_symlinks=False)),
            key=str.lower,
        )
    except OSError:
        return []
