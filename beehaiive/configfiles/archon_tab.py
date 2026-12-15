"""The Archon tab: Archon's home, its workflows, and each project's .archon."""

from __future__ import annotations

from ..records import Record
from .entries import entry, found, group, listing, pinned
from .scopes import project_sources
from .sources import LIVE_WARNING, Source, Target
from .walking import cut, walk
from .workspace import ConfigFiles

# Archon's workflow pack holds hundreds of files, so the usual walk limit cut it.
WORKFLOW_LIMIT = 2000


def archon(files: ConfigFiles) -> Record:
    home = files.archon()
    workflows = walk(home.root, "workflows", WORKFLOW_LIMIT)
    groups = [_home_group(home)]
    groups += _workflow_groups(home, workflows)
    groups += _project_groups(files)
    notes = [
        LIVE_WARNING.replace("This is", "The workflows folder is"),
        "Trigger bindings and their schedules are on the Triggers page.",
    ]
    if (warning := cut(workflows, WORKFLOW_LIMIT)) is not None:
        notes.append(f"Archon's workflows folder: {warning}")
    return listing("archon", groups, notes)


def _home_group(home: Source) -> Record:
    entries = [pinned(home, "config.yaml", "Archon's assistants and model tiers.")]
    entries += [
        entry(t, ".env", "Archon's environment. Values are hidden.")
        for t in found(home, [".env"])
    ]
    return group("archon", "Archon home", entries, detail=str(home.root), open_=True)


def _folder_key(path: str) -> str:
    """The workflow folder a path sits in, at most two levels below workflows/."""
    parts = path.split("/")
    if len(parts) > 3:
        return "/".join(parts[1:3])
    if len(parts) > 2:
        return parts[1]
    return ""


def _workflow_groups(home: Source, workflows: list[str]) -> list[Record]:
    by_folder: dict[str, list[Target]] = {}
    for target in found(home, workflows):
        by_folder.setdefault(_folder_key(target.path), []).append(target)
    return [
        group(
            f"archon:{key}",
            f"Workflows {key}" if key else "Workflows",
            [
                entry(t, t.path.removeprefix(f"workflows/{key}/") if key else t.path)
                for t in targets
            ],
            detail=str(home.root / "workflows" / key),
        )
        for key, targets in sorted(by_folder.items())
    ]


def _project_groups(files: ConfigFiles) -> list[Record]:
    groups: list[Record] = []
    for project, source in project_sources(files):
        if not (project.root / ".archon").is_dir():
            continue
        paths = [".archon/config.yaml"]
        paths += walk(project.root, ".archon/workflows")
        paths += walk(project.root, ".archon/commands")
        groups.append(
            group(
                source.id,
                project.label,
                [entry(t, t.path) for t in found(source, paths)],
                detail=str(project.root),
            )
        )
    return groups
