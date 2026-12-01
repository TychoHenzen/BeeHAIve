"""The Memory tab: one group per project memory folder, newest first."""

from __future__ import annotations

import os
import re
from pathlib import Path

from ..records import Record
from .entries import create, entry, found, group, listing
from .frontmatter import frontmatter, head
from .sources import Source, Target
from .store import MAX_BYTES
from .walking import folders, names
from .workspace import ConfigFiles

MEMORY_LINK = re.compile(r"\]\(([^)\s]+\.md)\)")
INDEX = "MEMORY.md"


def memory(files: ConfigFiles) -> Record:
    user = files.user()
    labels = files.projects.memory_labels()
    dated: list[tuple[float, Record]] = []
    for folder in folders(user.root / "projects"):
        item = _folder_group(user, folder, labels.get(folder, folder))
        if item is not None:
            dated.append(item)
    dated.sort(key=lambda pair: pair[0], reverse=True)
    return listing("memory", [g for _, g in dated])


def _folder_group(user: Source, folder: str, label: str) -> tuple[float, Record] | None:
    """The group for one memory folder with its modification time, if it has files."""
    memory_dir = user.root / "projects" / folder / "memory"
    files = names(memory_dir, ".md")
    if not files:
        return None
    base = f"projects/{folder}/memory"
    targets = found(user, (f"{base}/{n}" for n in files))
    # The whole index: a link far down still lists its memory.
    index_text = head(memory_dir / INDEX, MAX_BYTES) if INDEX in files else ""
    linked = set(MEMORY_LINK.findall(index_text))
    entries = [
        _memory_entry(t, linked)
        for t in sorted(targets, key=lambda t: t.absolute.name != INDEX)
    ]
    missing = sorted(link for link in linked if link not in files)
    warning = (
        "MEMORY.md links to files that are gone: " + ", ".join(missing)
        if missing
        else None
    )
    item = group(
        f"memory:{folder}",
        Path(label).name or label,
        entries,
        detail=label,
        warning=warning,
        create=create(user, base, "memory", "New memory"),
    )
    return _latest(memory_dir), item


def _memory_entry(target: Target, linked: set[str]) -> Record:
    name = target.absolute.name
    if name == INDEX:
        return entry(
            target, INDEX, "The index Claude reads at the start of every session."
        )
    fields = frontmatter(head(target.absolute))
    kind = fields.get("metadata.type") or fields.get("type")
    # A folder with no index lists nothing in it, so every memory is unlisted.
    unlisted = "" if name in linked else "not in MEMORY.md"
    return entry(
        target, target.absolute.stem, fields.get("description"), [kind or "", unlisted]
    )


def _latest(folder: Path) -> float:
    try:
        return max(e.stat().st_mtime for e in os.scandir(folder))
    except (OSError, ValueError):
        return 0.0
