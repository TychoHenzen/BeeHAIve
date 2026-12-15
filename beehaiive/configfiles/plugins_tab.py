"""The Plugins tab: every installed plugin, with a switch for enabledPlugins."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

from ..records import Record, as_dict, as_list, get_str
from .entries import described, entry, found, group, listing
from .sources import Source
from .walking import walk
from .workspace import ConfigFiles, InstalledPlugin, read_json

PLUGIN_FILES = (
    ".claude-plugin/plugin.json",
    "hooks/hooks.json",
    ".mcp.json",
    "README.md",
)
MANIFEST = ".claude-plugin/plugin.json"
NOTES = [
    "The switch sets enabledPlugins in your settings.json. A session "
    "started afterwards picks it up.",
    "Plugin files are read-only here: Claude Code replaces them on "
    "every update. Change a plugin in its source and publish it.",
]


@dataclass(frozen=True)
class Names:
    """Where a plugin came from and which projects also have it locally."""

    marketplaces: dict[str, str]
    projects: dict[str, str]


def plugins(files: ConfigFiles) -> Record:
    enabled = files.enabled_plugins()
    names = Names(
        files.marketplace_sources(),
        {str(Path(p.root)).lower(): p.label for p in files.projects.projects()},
    )
    on: list[Record] = []
    off: list[Record] = []
    for plugin in files.installed_plugins():
        is_on = enabled.get(plugin.id, False)
        item = plugin_entry(plugin, files.plugin(plugin), is_on, names)
        (on if is_on else off).append(item)
    synced = [
        plugin_entry(plugin, files.plugin(plugin), True, names)
        for plugin in files.synced_plugins()
    ]
    return listing(
        "plugins",
        [
            group(
                "plugins:on",
                "Turned on",
                on,
                detail=_loaded(on, "Files Claude Code loads from these plugins"),
                open_=True,
            ),
            group("plugins:synced", "Synced from claude.ai", synced),
            group(
                "plugins:off",
                "Installed, turned off",
                off,
                detail=_loaded(off, "Files in these plugins that Claude Code skips"),
                open_=True,
            ),
        ],
        NOTES,
    )


def _loaded(entries: list[Record], what: str) -> str | None:
    """The group's file count, kept apart so a switched-off plugin's files are
    never read as loaded ones."""
    count = sum(
        len(as_list(e.get("children"))) + (1 if e.get("path") else 0) for e in entries
    )
    return f"{what}: {count}." if entries else None


def _children(plugin: InstalledPlugin, source: Source) -> list[Record]:
    paths = list(PLUGIN_FILES)
    paths += walk(plugin.root, "skills", name="SKILL.md")
    paths += walk(plugin.root, "agents") + walk(plugin.root, "commands")
    return [
        described(t, t.path) if t.absolute.suffix == ".md" else entry(t, t.path)
        for t in found(source, paths)
    ]


def _badges(plugin: InstalledPlugin, names: Names) -> list[str]:
    local = [names.projects.get(str(Path(p)).lower(), p) for p in plugin.local_projects]
    origin = names.marketplaces.get(plugin.marketplace) or plugin.marketplace
    return [
        plugin.version,
        f"from {origin}",
        f"also local in {len(local)} project(s)" if local else "",
    ]


def _toggle(plugin: InstalledPlugin, is_on: bool) -> Record:
    return {"plugin": plugin.id, "enabled": is_on}


def plugin_entry(
    plugin: InstalledPlugin, source: Source, is_on: bool, names: Names
) -> Record:
    manifest = as_dict(read_json(plugin.root / MANIFEST)) or {}
    children = _children(plugin, source)
    main = next((c for c in children if c["path"] == MANIFEST), None)
    return {
        "source": source.id if main else None,
        "path": main["path"] if main else None,
        "title": plugin.name,
        "description": get_str(manifest, "description"),
        "kind": "plugin",
        "editable": False,
        "deletable": False,
        "exists": True,
        "badges": [b for b in _badges(plugin, names) if b],
        "children": [c for c in children if c is not main],
        # A synced plugin has no switch: claude.ai decides whether it loads.
        **({} if plugin.synced else {"toggle": _toggle(plugin, is_on)}),
    }
