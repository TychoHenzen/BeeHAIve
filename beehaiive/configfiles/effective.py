"""The Hooks, Plugins and MCP tabs: what is in effect, and the file behind each.

Hooks and MCP servers are declared in several files (your settings, each
project's settings, each enabled plugin), so these tabs read them all and list
one entry per hook or server, each opening the file that declares it.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from pathlib import Path, PureWindowsPath
from urllib.parse import urlsplit

from ..records import Record, as_dict, as_list, dig, get_str
from .catalog import Catalog, described, entry, found, group, listing, static, walk
from .sources import Source, Target
from .workspace import InstalledPlugin, read_json

# A command that is one path to a program: a separator, and a program's suffix
# at the very end.
WHOLE_PATH = re.compile(r"[\\/].*\.(?:exe|cmd|bat|ps1|sh|py|js|mjs|cjs)$", re.I)

PLUGIN_FILES = (
    ".claude-plugin/plugin.json",
    "hooks/hooks.json",
    ".mcp.json",
    "README.md",
)


def hook_entries(hooks: object, target: Target) -> list[Record]:
    """One entry per hook command in a settings-style "hooks" object."""
    entries: list[Record] = []
    for event, matchers in (as_dict(hooks) or {}).items():
        for matcher in as_list(matchers):
            pattern = get_str(as_dict(matcher), "matcher") or ""
            for hook in as_list(dig(matcher, "hooks")):
                record = as_dict(hook)
                kind = get_str(record, "type") or "command"
                action = (
                    get_str(record, "command")
                    or get_str(record, "prompt")
                    or get_str(record, "url")
                    or ""
                )
                timeout = (record or {}).get("timeout")
                # No matcher, or "*", fires on every occurrence of the event,
                # which is not always a tool call (SessionStart, Stop, ...).
                narrowed = pattern not in ("", "*")
                entries.append(
                    entry(
                        target,
                        f"{event} - {pattern}" if narrowed else event,
                        action,
                        [
                            kind,
                            f"timeout {timeout}s" if isinstance(timeout, int) else "",
                        ],
                        find=action,
                        event=event,
                    )
                )
    return entries


def program(command: str) -> str:
    """The program a stdio server runs, without anything after it.

    Only the text decides. The command comes from files a cloned repository or
    a plugin can write, and looking a path up on disk could reach a network
    share and hand it the user's Windows credentials.
    """
    command = command.strip()
    if not command:
        return ""
    # A whole path with spaces in it, such as one under Program Files.
    if WHOLE_PATH.search(command):
        return PureWindowsPath(command).name
    return PureWindowsPath(command.split()[0]).name


def host(url: str) -> str:
    """Where an http server lives: scheme, host and port, never path or query."""
    try:
        parts = urlsplit(url)
        port = f":{parts.port}" if parts.port else ""
    except ValueError:
        return "a URL"
    return f"{parts.scheme}://{parts.hostname}{port}" if parts.hostname else "a URL"


def server_entries(servers: object, target: Target | None, scope: str) -> list[Record]:
    """One entry per MCP server: its program or host and its setting names.

    Arguments, a URL's path and query, and env and header values can all hold a
    token, so the list shows none of them. Opening the file shows everything.
    """
    entries: list[Record] = []
    for name, raw in (as_dict(servers) or {}).items():
        config = as_dict(raw) or {}
        url = get_str(config, "url")
        where = host(url) if url else program(get_str(config, "command") or "")
        transport = get_str(config, "type") or ("http" if url else "stdio")
        secrets = sorted(
            (as_dict(config.get("env")) or {}) | (as_dict(config.get("headers")) or {})
        )
        description = where + (f"\nenv: {', '.join(secrets)}" if secrets else "")
        badges = [transport, scope]
        if target is None:
            entries.append(static(name, description, "mcp", badges))
        else:
            entries.append(entry(target, name, description, badges, find=f'"{name}"'))
    return entries


def plugin_servers(data: object) -> object:
    """A plugin's .mcp.json holds servers under mcpServers or at the top."""
    record = as_dict(data) or {}
    return record.get("mcpServers", record)


class Effective:
    def __init__(self, catalog: Catalog) -> None:
        self.catalog = catalog
        self.files = catalog.files

    def _settings_sources(self) -> list[tuple[str, Source, str]]:
        user = self.files.user()
        found_files: list[tuple[str, Source, str]] = [
            ("Your settings", user, "settings.json"),
            ("Your local settings", user, "settings.local.json"),
        ]
        for project, source in self.catalog.project_sources():
            found_files.append((project.label, source, ".claude/settings.json"))
            found_files.append(
                (f"{project.label} (local)", source, ".claude/settings.local.json")
            )
        return found_files

    def hooks(self) -> Record:
        groups: list[Record] = []
        for title, source, path in self._settings_sources():
            for target in found(source, [path]):
                hooks = dig(read_json(target.absolute), "hooks")
                entries = hook_entries(hooks, target)
                groups.append(
                    group(
                        f"{source.id}:{path}",
                        title,
                        entries,
                        detail=str(target.absolute),
                        open_=source.id == "user",
                    )
                )
        for plugin, source in self.catalog.plugin_sources():
            targets = found(source, ["hooks/hooks.json"])
            entries = [
                e
                for t in targets
                for e in hook_entries(dig(read_json(t.absolute), "hooks"), t)
            ]
            groups.append(
                group(
                    source.id,
                    f"Plugin {plugin.name}",
                    entries,
                    detail=f"{plugin.id} {plugin.version}",
                )
            )
        user = self.files.user()
        scripts: list[Record] = []
        for target in found(user, walk(user.root, "hooks")):
            used = sorted({str(e) for e in _events_using(groups, target.absolute.name)})
            scripts.append(
                entry(
                    target,
                    target.path.removeprefix("hooks/"),
                    None,
                    [f"run on {', '.join(used)}" if used else ""],
                )
            )
        groups.append(
            group(
                "user:hooks", "Hook scripts", scripts, detail=str(user.root / "hooks")
            )
        )
        return listing(
            "hooks",
            groups,
            [
                "A hook opens the settings file that declares it. Edit the hooks "
                "block there; the scripts it runs are listed last."
            ],
        )

    def plugins(self) -> Record:
        enabled = self.files.enabled_plugins()
        sources = self.files.marketplace_sources()
        labels = {
            str(Path(p.root)).lower(): p.label for p in self.files.projects.projects()
        }
        on: list[Record] = []
        off: list[Record] = []
        for plugin in self.files.installed_plugins():
            source = self.files.plugin(plugin)
            record = on if enabled.get(plugin.id) else off
            record.append(
                self._plugin_entry(
                    plugin, source, enabled.get(plugin.id, False), sources, labels
                )
            )
        return listing(
            "plugins",
            [
                group("plugins:on", "Turned on", on, open_=True),
                group("plugins:off", "Installed, turned off", off, open_=True),
            ],
            [
                "The switch sets enabledPlugins in your settings.json. A session "
                "started afterwards picks it up.",
                "Plugin files are read-only here: Claude Code replaces them on "
                "every update. Change a plugin in its source and publish it.",
            ],
        )

    def _plugin_entry(
        self,
        plugin: InstalledPlugin,
        source: Source,
        is_on: bool,
        sources: dict[str, str],
        labels: dict[str, str],
    ) -> Record:
        manifest = (
            as_dict(read_json(plugin.root / ".claude-plugin" / "plugin.json")) or {}
        )
        paths = list(PLUGIN_FILES)
        paths += walk(plugin.root, "skills", name="SKILL.md")
        paths += walk(plugin.root, "agents") + walk(plugin.root, "commands")
        children = [
            described(t, t.path) if t.absolute.suffix == ".md" else entry(t, t.path)
            for t in found(source, paths)
        ]
        main = next(
            (c for c in children if c["path"] == ".claude-plugin/plugin.json"), None
        )
        local = [labels.get(str(Path(p)).lower(), p) for p in plugin.local_projects]
        badges = [
            plugin.version,
            f"from {sources.get(plugin.marketplace) or plugin.marketplace}",
            f"also local in {len(local)} project(s)" if local else "",
        ]
        description = get_str(manifest, "description")
        return {
            "source": source.id if main else None,
            "path": main["path"] if main else None,
            "title": plugin.name,
            "description": description,
            "kind": "plugin",
            "editable": False,
            "deletable": False,
            "exists": True,
            "badges": [b for b in badges if b],
            "children": [c for c in children if c is not main],
            "toggle": {"plugin": plugin.id, "enabled": is_on},
        }

    def mcp(self) -> Record:
        state = self.files.projects.state()
        groups = [
            group(
                "mcp:user",
                "Your servers (~/.claude.json)",
                server_entries(state.get("mcpServers"), None, "user"),
                detail="Add or remove these with claude mcp add and claude mcp remove.",
                open_=True,
            )
        ]
        for key, value in (as_dict(state.get("projects")) or {}).items():
            servers = server_entries(dig(value, "mcpServers"), None, "local")
            if servers:
                groups.append(
                    group(
                        f"mcp:local:{key}",
                        f"{Path(key).name or key} (local, ~/.claude.json)",
                        servers,
                        detail=key,
                    )
                )
        for project, source in self.catalog.project_sources():
            for target in found(source, [".mcp.json"]):
                servers = dig(read_json(target.absolute), "mcpServers")
                groups.append(
                    group(
                        source.id,
                        f"{project.label} (.mcp.json)",
                        server_entries(servers, target, "project")
                        or [entry(target, ".mcp.json")],
                        detail=str(target.absolute),
                    )
                )
        for plugin, source in self.catalog.plugin_sources():
            entries: list[Record] = []
            for target in found(source, [".mcp.json"]):
                entries += server_entries(
                    plugin_servers(read_json(target.absolute)), target, "plugin"
                )
            manifest = found(source, [".claude-plugin/plugin.json"])
            for target in manifest:
                entries += server_entries(
                    dig(read_json(target.absolute), "mcpServers"), target, "plugin"
                )
            groups.append(
                group(
                    source.id,
                    f"Plugin {plugin.name}",
                    entries,
                    detail=f"{plugin.id} {plugin.version}",
                )
            )
        return listing(
            "mcp",
            groups,
            [
                "This list shows each server's program or host and the names of "
                "its environment variables and headers. It leaves out their "
                "values, arguments and URL paths, which can hold tokens. Opening "
                "a .mcp.json file shows all of it."
            ],
        )


def _events_using(groups: Sequence[Record], file_name: str) -> list[str]:
    """The events whose hook command names this script as a whole file name."""
    # guard.py must not match rule-guard.py or guard.py.bak.
    named = re.compile(rf"(?<![\w.-]){re.escape(file_name)}(?![\w.-])")
    events: list[str] = []
    for item in groups:
        for hook in as_list(item.get("entries")):
            record = as_dict(hook) or {}
            if named.search(str(record.get("description") or "")):
                events.append(str(record.get("event")))
    return events
