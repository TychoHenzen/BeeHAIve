"""A project folder Claude Code knows, and how its names are derived."""

from __future__ import annotations

import hashlib
import os
import re
from dataclasses import dataclass
from pathlib import Path

# Claude Code names a project's folder under ~/.claude/projects by replacing
# every character that is not a letter or digit with a dash.
UNSAFE_IN_FOLDER_NAME = re.compile(r"[^A-Za-z0-9]")


@dataclass(frozen=True)
class Project:
    id: str
    root: Path
    label: str


def inside(path: Path, folder: Path) -> bool:
    """Whether path is folder or lies under it, compared the way Windows does."""
    child = os.path.normcase(str(path))
    parent = os.path.normcase(str(folder)).rstrip("\\/")
    return child == parent or child.startswith(parent + os.sep)


def memory_folder_name(project_path: str) -> str:
    return UNSAFE_IN_FOLDER_NAME.sub("-", project_path)


def project_id(root: Path) -> str:
    key = os.path.normcase(str(root)).encode("utf-8")
    return hashlib.sha256(key).hexdigest()[:12]


def project_label(root: Path) -> str:
    return root.name or str(root).rstrip("\\/")
