"""The MCP servers tab: each server's program or host and its setting names."""

from __future__ import annotations

import re
from pathlib import Path, PureWindowsPath
from urllib.parse import urlsplit

from ..records import Record, as_dict, dig, get_str
from .entries import entry, found, group, listing, static
from .scopes import plugin_sources, project_sources
from .sources import Target
from .workspace import ConfigFiles, read_json

# A command that is one path to a program: a separator, and a program's suffix
# at the very end.
WHOLE_PATH = re.compile(r"[\\/].*\.(?:exe|cmd|bat|ps1|sh|py|js|mjs|cjs)$", re.I)

NOTE = (
    "This list shows each server's program or host and the names of "
    "its environment variables and headers. It leaves out their "
    "values, arguments and URL paths, which can hold tokens. Opening "
    "a .mcp.json file shows all of it."
)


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
    return [
        _server_entry(name, as_dict(raw) or {}, target, scope)
        for name, raw in (as_dict(servers) or {}).items()
    ]


def _server_entry(
    name: str, config: Record, target: Target | None, scope: str
) -> Record:
    description = _where(config) + _setting_names(config)
    badges = [_transport(config), scope]
    if target is None:
        return static(name, description, "mcp", badges)
    return entry(target, name, description, badges, find=f'"{name}"')


def _where(config: Record) -> str:
    url = get_str(config, "url")
    if url:
        return host(url)
    return program(get_str(config, "command") or "")


def _transport(config: Record) -> str:
    return get_str(config, "type") or ("http" if get_str(config, "url") else "stdio")


def _setting_names(config: Record) -> str:
    """The names of the server's env variables and headers, never their values."""
    env = as_dict(config.get("env")) or {}
    headers = as_dict(config.get("headers")) or {}
    names = sorted(env | headers)
    return f"\nenv: {', '.join(names)}" if names else ""


def plugin_servers(data: object) -> object:
    """A plugin's .mcp.json holds servers under mcpServers or at the top."""
    record = as_dict(data) or {}
    return record.get("mcpServers", record)


def mcp(files: ConfigFiles) -> Record:
    groups = _state_groups(files) + _project_groups(files) + _plugin_groups(files)
    return listing("mcp", groups, [NOTE])


def _state_groups(files: ConfigFiles) -> list[Record]:
    state = files.projects.state()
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
    return groups


def _project_groups(files: ConfigFiles) -> list[Record]:
    return [
        group(
            source.id,
            f"{project.label} (.mcp.json)",
            server_entries(
                dig(read_json(target.absolute), "mcpServers"), target, "project"
            )
            or [entry(target, ".mcp.json")],
            detail=str(target.absolute),
        )
        for project, source in project_sources(files)
        for target in found(source, [".mcp.json"])
    ]


def _plugin_groups(files: ConfigFiles) -> list[Record]:
    groups: list[Record] = []
    for plugin, source in plugin_sources(files):
        entries: list[Record] = []
        for target in found(source, [".mcp.json"]):
            servers = plugin_servers(read_json(target.absolute))
            entries += server_entries(servers, target, "plugin")
        for target in found(source, [".claude-plugin/plugin.json"]):
            servers = dig(read_json(target.absolute), "mcpServers")
            entries += server_entries(servers, target, "plugin")
        groups.append(
            group(
                source.id,
                f"Plugin {plugin.name}",
                entries,
                detail=f"{plugin.id} {plugin.version}",
            )
        )
    return groups
