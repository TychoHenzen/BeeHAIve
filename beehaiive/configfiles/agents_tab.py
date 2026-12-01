"""The Agents and commands tab: user, project and plugin agents and commands."""

from __future__ import annotations

from ..records import Record
from .entries import create, described, found, group, listing
from .scopes import plugin_sources, project_sources
from .walking import cut, names, walk
from .workspace import ConfigFiles


def agents(files: ConfigFiles) -> Record:
    groups = _user_groups(files)
    groups += _project_groups(files)
    groups += _plugin_groups(files)
    return listing("agents", groups)


def _user_groups(files: ConfigFiles) -> list[Record]:
    user = files.user()
    mine = found(user, (f"agents/{n}" for n in names(user.root / "agents", ".md")))
    commands = walk(user.root, "commands")
    return [
        group(
            "user:agents",
            "Your agents",
            [described(t) for t in mine],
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


def _project_groups(files: ConfigFiles) -> list[Record]:
    groups: list[Record] = []
    for project, source in project_sources(files):
        agents_dir = project.root / ".claude" / "agents"
        paths = [f".claude/agents/{n}" for n in names(agents_dir, ".md")]
        if (project.root / ".claude" / "commands").is_dir():
            paths += walk(project.root, ".claude/commands")
        groups.append(
            group(
                source.id,
                project.label,
                [described(t, t.path) for t in found(source, paths)],
                detail=str(project.root),
            )
        )
    return groups


def _plugin_groups(files: ConfigFiles) -> list[Record]:
    groups: list[Record] = []
    for plugin, source in plugin_sources(files):
        paths = walk(plugin.root, "agents") + walk(plugin.root, "commands")
        markdown = [t for t in found(source, paths) if t.absolute.suffix == ".md"]
        groups.append(
            group(
                source.id,
                f"Plugin {plugin.name}",
                [described(t, t.path) for t in markdown],
                detail=f"{plugin.id} {plugin.version}",
            )
        )
    return groups
