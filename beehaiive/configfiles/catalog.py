"""What each tab of the Config page lists.

Every tab answers with the same shape: groups of entries, where an entry names
a (source, path) the editor can open. Listing reads names and front matter
only; the editor fetches a file's text when it is picked. Each walk is bounded
and stays inside a known folder: ~/.claude holds hundreds of project folders
and ~/.archon a large database and every run's worktree.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable, Iterable, Sequence
from pathlib import Path

from ..records import Record, as_dict
from .frontmatter import frontmatter, head
from .roots import Project
from .sources import LIVE_WARNING, SKIPPED_FOLDERS, ConfigFileError, Source, Target
from .store import MAX_BYTES
from .workspace import ConfigFiles, InstalledPlugin

WALK_LIMIT = 400
FOLDER_LIMIT = 4000
# How many of a skill's own files (scripts, references) its entry lists.
SKILL_FILES = 40
MEMORY_LINK = re.compile(r"\]\(([^)\s]+\.md)\)")
SETTINGS_NOTE = (
    "Claude Code reads these when a session starts. Its env block can hold "
    "secrets, so take care when sharing your screen."
)
STATE_NOTE = (
    "~/.claude.json is Claude Code's own state file, which it rewrites all the "
    "time, so it is not editable here. Its MCP servers are on the MCP tab."
)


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
    try:
        return sorted(
            (e.name for e in os.scandir(folder) if e.is_dir(follow_symlinks=False)),
            key=str.lower,
        )
    except OSError:
        return []


def entry(
    target: Target,
    title: str | None = None,
    description: str | None = None,
    badges: Iterable[str] = (),
    children: Sequence[Record] = (),
    **extra: object,
) -> Record:
    return {
        "source": target.source,
        "path": target.path,
        "title": title or target.path,
        "description": description,
        "kind": target.kind,
        "editable": target.editable,
        "deletable": target.deletable,
        "exists": target.absolute.is_file(),
        "badges": [b for b in badges if b],
        "children": list(children),
        **extra,
    }


def static(
    title: str, description: str | None, kind: str, badges: Iterable[str] = ()
) -> Record:
    """An entry the editor cannot open, because there is no file it may show."""
    return {
        "source": None,
        "path": None,
        "title": title,
        "description": description,
        "kind": kind,
        "editable": False,
        "deletable": False,
        "exists": True,
        "badges": [b for b in badges if b],
        "children": [],
    }


def pinned(source: Source, path: str, description: str | None = None) -> Record:
    """An entry for a file a tab always lists, even one the rules refuse.

    Such a file may be a link to a place outside its folder, such as a CLAUDE.md
    kept in a dotfiles repository. The entry then says why it does not open,
    instead of the whole tab failing.
    """
    try:
        target = source.target(path)
    except ConfigFileError as error:
        return static(path, error.message, "refused", ["not opened here"])
    return entry(target, path, description)


def described(target: Target, title: str | None = None) -> Record:
    """An entry titled and described from the file's front matter."""
    fields = frontmatter(head(target.absolute))
    return entry(
        target,
        title or fields.get("name") or target.absolute.stem,
        fields.get("description"),
    )


def group(
    ident: str,
    title: str,
    entries: Sequence[Record],
    *,
    detail: str | None = None,
    warning: str | None = None,
    create: Record | None = None,
    open_: bool = False,
) -> Record:
    return {
        "id": ident,
        "title": title,
        "detail": detail,
        "warning": warning,
        "entries": list(entries),
        "create": create,
        "open": open_,
    }


def create(source: Source, folder: str, kind: str, label: str) -> Record:
    return {"source": source.id, "dir": folder, "kind": kind, "label": label}


def found(source: Source, paths: Iterable[str]) -> list[Target]:
    """The targets among paths that exist, in order."""
    return [
        t for p in paths if (t := source.find(p)) is not None and t.absolute.is_file()
    ]


def listing(tab: str, groups: Sequence[Record], notes: Sequence[str] = ()) -> Record:
    return {
        "tab": tab,
        "groups": [g for g in groups if g["entries"] or g["create"]],
        "notes": list(notes),
    }


class Catalog:
    def __init__(self, files: ConfigFiles) -> None:
        self.files = files

    def tab(self, name: str) -> Record:
        tabs: dict[str, Callable[[], Record]] = {
            "instructions": self.instructions,
            "memory": self.memory,
            "skills": self.skills,
            "agents": self.agents,
            "settings": self.settings,
            "archon": self.archon,
        }
        return tabs[name]()

    def project_sources(self) -> list[tuple[Project, Source]]:
        return [(p, self.files.project(p)) for p in self.files.projects.projects()]

    def plugin_sources(self) -> list[tuple[InstalledPlugin, Source]]:
        enabled = self.files.enabled_plugins()
        return [
            (p, self.files.plugin(p))
            for p in self.files.installed_plugins()
            if enabled.get(p.id)
        ]

    # Instructions: CLAUDE.md, AGENTS.md and rules

    def instructions(self) -> Record:
        user = self.files.user()
        rules = found(user, (f"rules/{n}" for n in names(user.root / "rules", ".md")))
        groups = [
            group(
                "user",
                "Every project",
                [pinned(user, "CLAUDE.md", "Your instructions for every session.")]
                + [described(t, t.absolute.name) for t in rules],
                detail=str(user.root),
                create=create(user, "rules", "rule", "New rule"),
                open_=True,
            )
        ]
        for project, source in self.project_sources():
            paths = ["CLAUDE.md", "CLAUDE.local.md", "AGENTS.md", ".claude/CLAUDE.md"]
            paths += [
                f".claude/rules/{n}"
                for n in names(project.root / ".claude" / "rules", ".md")
            ]
            targets = found(source, paths)
            groups.append(
                group(
                    source.id,
                    project.label,
                    [entry(t, t.path) for t in targets],
                    detail=str(project.root),
                )
            )
        return listing("instructions", groups)

    # Memory: one group per project memory folder, newest first

    def memory(self) -> Record:
        user = self.files.user()
        labels = self.files.projects.memory_labels()
        dated: list[tuple[float, Record]] = []
        for folder in folders(user.root / "projects"):
            memory = user.root / "projects" / folder / "memory"
            files = names(memory, ".md")
            if not files:
                continue
            base = f"projects/{folder}/memory"
            targets = found(user, (f"{base}/{n}" for n in files))
            # The whole index: a link far down still lists its memory.
            index_text = (
                head(memory / "MEMORY.md", MAX_BYTES) if "MEMORY.md" in files else ""
            )
            linked = set(MEMORY_LINK.findall(index_text))
            missing = sorted(link for link in linked if link not in files)
            entries: list[Record] = []
            for target in sorted(targets, key=lambda t: t.absolute.name != "MEMORY.md"):
                name = target.absolute.name
                if name == "MEMORY.md":
                    entries.append(
                        entry(
                            target,
                            "MEMORY.md",
                            "The index Claude reads at the start of every session.",
                        )
                    )
                    continue
                fields = frontmatter(head(target.absolute))
                kind = fields.get("metadata.type") or fields.get("type")
                unlisted = (
                    "not in MEMORY.md" if index_text and name not in linked else ""
                )
                entries.append(
                    entry(
                        target,
                        target.absolute.stem,
                        fields.get("description"),
                        [kind or "", unlisted],
                    )
                )
            warning = (
                "MEMORY.md links to files that are gone: " + ", ".join(missing)
                if missing
                else None
            )
            label = labels.get(folder, folder)
            dated.append(
                (
                    _latest(memory),
                    group(
                        f"memory:{folder}",
                        Path(label).name or label,
                        entries,
                        detail=label,
                        warning=warning,
                        create=create(user, base, "memory", "New memory"),
                    ),
                )
            )
        dated.sort(key=lambda pair: pair[0], reverse=True)
        return listing("memory", [g for _, g in dated])

    # Skills

    def skills(self) -> Record:
        user = self.files.user()
        off = {
            name
            for name, value in (
                as_dict(self.files.user_settings().get("skillOverrides")) or {}
            ).items()
            if value == "off"
        }
        mine: list[Record] = []
        for name in folders(user.root / "skills"):
            if name not in ("synced", ".trash"):
                mine += skill_entries(user, f"skills/{name}", off)
        groups = [
            group(
                "user",
                "Your skills",
                mine,
                detail=str(user.root / "skills"),
                create=create(user, "skills", "skill", "New skill"),
                open_=True,
            ),
            group(
                "user:synced",
                "Synced from claude.ai",
                skill_entries(user, "skills/synced", off),
                detail="Read-only here: the claude.ai skill sync replaces these.",
            ),
        ]
        for project, source in self.project_sources():
            groups.append(
                group(
                    source.id,
                    project.label,
                    skill_entries(source, ".claude/skills", off),
                    detail=str(project.root),
                )
            )
        for plugin, source in self.plugin_sources():
            groups.append(
                group(
                    source.id,
                    f"Plugin {plugin.name}",
                    skill_entries(source, "skills", off, prefix=f"{plugin.name}:"),
                    detail=f"{plugin.id} {plugin.version}",
                )
            )
        return listing(
            "skills",
            groups,
            [
                "A skill marked off is turned off by skillOverrides in your "
                "settings.json."
            ],
        )

    # Agents and commands

    def agents(self) -> Record:
        user = self.files.user()
        commands = walk(user.root, "commands")
        groups = [
            group(
                "user:agents",
                "Your agents",
                [
                    described(t)
                    for t in found(
                        user,
                        (f"agents/{n}" for n in names(user.root / "agents", ".md")),
                    )
                ],
                detail=str(user.root / "agents"),
                create=create(user, "agents", "agent", "New agent"),
                open_=True,
            ),
            group(
                "user:commands",
                "Your slash commands",
                [
                    described(t, t.path.removeprefix("commands/"))
                    for t in found(user, commands)
                ],
                detail=str(user.root / "commands"),
                warning=cut(commands),
                create=create(user, "commands", "command", "New command"),
            ),
        ]
        for project, source in self.project_sources():
            paths = [
                f".claude/agents/{n}"
                for n in names(project.root / ".claude" / "agents", ".md")
            ]
            paths += (
                walk(project.root, ".claude/commands")
                if (project.root / ".claude" / "commands").is_dir()
                else []
            )
            groups.append(
                group(
                    source.id,
                    project.label,
                    [described(t, t.path) for t in found(source, paths)],
                    detail=str(project.root),
                )
            )
        for plugin, source in self.plugin_sources():
            paths = walk(plugin.root, "agents") + walk(plugin.root, "commands")
            groups.append(
                group(
                    source.id,
                    f"Plugin {plugin.name}",
                    [
                        described(t, t.path)
                        for t in found(source, paths)
                        if t.absolute.suffix == ".md"
                    ],
                    detail=f"{plugin.id} {plugin.version}",
                )
            )
        return listing("agents", groups)

    # Settings

    def settings(self) -> Record:
        user = self.files.user()
        others = found(user, ("settings.local.json", "keybindings.json"))
        groups = [
            group(
                "user",
                "Every project",
                [pinned(user, "settings.json")] + [entry(t, t.path) for t in others],
                detail=str(user.root),
                open_=True,
            )
        ]
        for project, source in self.project_sources():
            paths = (".claude/settings.json", ".claude/settings.local.json")
            groups.append(
                group(
                    source.id,
                    project.label,
                    [entry(t, t.path) for t in found(source, paths)],
                    detail=str(project.root),
                )
            )
        return listing("settings", groups, [SETTINGS_NOTE, STATE_NOTE])

    # Archon

    def archon(self) -> Record:
        archon = self.files.archon()
        home = [pinned(archon, "config.yaml", "Archon's assistants and model tiers.")]
        home += [
            entry(t, ".env", "Archon's environment. Values are hidden.")
            for t in found(archon, [".env"])
        ]
        groups = [
            group("archon", "Archon home", home, detail=str(archon.root), open_=True)
        ]
        workflows = walk(archon.root, "workflows")
        by_folder: dict[str, list[Target]] = {}
        for target in found(archon, workflows):
            parts = target.path.split("/")
            key = (
                "/".join(parts[1:3])
                if len(parts) > 3
                else "/".join(parts[1:2])
                if len(parts) > 2
                else ""
            )
            by_folder.setdefault(key, []).append(target)
        for key, targets in sorted(by_folder.items()):
            groups.append(
                group(
                    f"archon:{key}",
                    f"Workflows {key}" if key else "Workflows",
                    [
                        entry(
                            t,
                            t.path.removeprefix(f"workflows/{key}/") if key else t.path,
                        )
                        for t in targets
                    ],
                    detail=str(archon.root / "workflows" / key),
                )
            )
        for project, source in self.project_sources():
            if not (project.root / ".archon").is_dir():
                continue
            paths = [".archon/config.yaml"]
            paths += walk(project.root, ".archon/workflows") + walk(
                project.root, ".archon/commands"
            )
            groups.append(
                group(
                    source.id,
                    project.label,
                    [entry(t, t.path) for t in found(source, paths)],
                    detail=str(project.root),
                )
            )
        notes = [
            LIVE_WARNING.replace("This is", "The workflows folder is"),
            "Trigger bindings and their schedules are on the Triggers page.",
        ]
        if (warning := cut(workflows)) is not None:
            notes.append(f"Archon's workflows folder: {warning}")
        return listing("archon", groups, notes)


def skill_entries(
    source: Source, folder: str, off: set[str], prefix: str = ""
) -> list[Record]:
    """One entry per SKILL.md under folder, with the skill's other files inside.

    Skills are found by name first, so a skill with hundreds of resource files
    cannot push the others off the list.
    """
    skills = sorted(
        (p.rsplit("/", 1)[0] for p in walk(source.root, folder, name="SKILL.md")),
        key=str.lower,
    )
    entries: list[Record] = []
    for skill in skills:
        main = source.find(f"{skill}/SKILL.md")
        if main is None:
            continue
        nested = [s for s in skills if s != skill and s.startswith(f"{skill}/")]
        others = found(
            source,
            (
                p
                for p in walk(source.root, skill, SKILL_FILES + 1)
                if p != f"{skill}/SKILL.md"
                and not any(p.startswith(f"{s}/") for s in nested)
            ),
        )
        fields = frontmatter(head(main.absolute))
        name = fields.get("name") or skill.rsplit("/", 1)[-1]
        badge = "off" if name in off or f"{prefix}{name}" in off else ""
        entries.append(
            entry(
                main,
                f"{prefix}{name}",
                fields.get("description"),
                [badge],
                [
                    entry(t, t.path.removeprefix(f"{skill}/"))
                    for t in others[:SKILL_FILES]
                ],
            )
        )
    return entries


def _latest(folder: Path) -> float:
    try:
        return max(e.stat().st_mtime for e in os.scandir(folder))
    except (OSError, ValueError):
        return 0.0
