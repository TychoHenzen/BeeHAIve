"""What each tab of the Config page lists.

Every tab answers with the same shape: groups of entries (see `entries`). The
Instructions and Settings tabs are small enough to live here; the others have a
module each, named for their tab.
"""

from __future__ import annotations

from collections.abc import Callable

from ..records import Record
from .agents_tab import agents
from .archon_tab import archon
from .entries import create, described, entry, found, group, listing, pinned
from .memory_tab import memory
from .project import Project
from .scopes import plugin_sources, project_sources
from .skills_tab import skills
from .sources import Source
from .walking import names
from .workspace import ConfigFiles, InstalledPlugin

SETTINGS_NOTE = (
    "Claude Code reads these when a session starts. Its env block can hold "
    "secrets, so take care when sharing your screen."
)
STATE_NOTE = (
    "~/.claude.json is Claude Code's own state file, which it rewrites all the "
    "time, so it is not editable here. Its MCP servers are on the MCP tab."
)
PROJECT_INSTRUCTIONS = (
    "CLAUDE.md",
    "CLAUDE.local.md",
    "AGENTS.md",
    ".claude/CLAUDE.md",
)
PROJECT_SETTINGS = (".claude/settings.json", ".claude/settings.local.json")


class Catalog:
    def __init__(self, files: ConfigFiles) -> None:
        self.files = files

    def tab(self, name: str) -> Record:
        tabs: dict[str, Callable[[], Record]] = {
            "instructions": self.instructions,
            "memory": lambda: memory(self.files),
            "skills": lambda: skills(self.files),
            "agents": lambda: agents(self.files),
            "settings": self.settings,
            "archon": lambda: archon(self.files),
        }
        return tabs[name]()

    def project_sources(self) -> list[tuple[Project, Source]]:
        return project_sources(self.files)

    def plugin_sources(self) -> list[tuple[InstalledPlugin, Source]]:
        return plugin_sources(self.files)

    def instructions(self) -> Record:
        """CLAUDE.md, AGENTS.md and rules."""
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
            rules_dir = project.root / ".claude" / "rules"
            paths = list(PROJECT_INSTRUCTIONS)
            paths += [f".claude/rules/{n}" for n in names(rules_dir, ".md")]
            groups.append(
                group(
                    source.id,
                    project.label,
                    [entry(t, t.path) for t in found(source, paths)],
                    detail=str(project.root),
                )
            )
        return listing("instructions", groups)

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
            groups.append(
                group(
                    source.id,
                    project.label,
                    [entry(t, t.path) for t in found(source, PROJECT_SETTINGS)],
                    detail=str(project.root),
                )
            )
        return listing("settings", groups, [SETTINGS_NOTE, STATE_NOTE])
