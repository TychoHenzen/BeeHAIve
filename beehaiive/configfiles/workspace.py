"""The sources the Config page can open, looked up by the id the browser sends."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

from ..records import Record, as_dict, as_list, get_str
from .claude_settings import ClaudeSettings
from .policy import PolicyReader, no_policy
from .project import Project
from .registry import ProjectRegistry
from .sources import (
    ARCHON_RULES,
    PLUGIN_RULES,
    PROJECT_RULES,
    SOURCE_ID,
    USER_RULES,
    ConfigFileError,
    Source,
    Target,
)
from .store import decode, digest, load, save
from .walking import folders

PLUGIN_ID = re.compile(r"[A-Za-z0-9._-]{1,80}@[A-Za-z0-9._-]{1,80}")
# The marketplace name a plugin from the claude.ai sync is listed under.
SYNCED_MARKETPLACE = "claude.ai"


@dataclass(frozen=True)
class InstalledPlugin:
    id: str
    root: Path
    version: str
    updated: str | None
    # Project folders where the plugin is installed for that project only.
    local_projects: tuple[str, ...]
    # Kept by the claude.ai sync, not by the install registry or enabledPlugins.
    synced: bool = False

    @property
    def name(self) -> str:
        return self.id.partition("@")[0]

    @property
    def marketplace(self) -> str:
        return self.id.partition("@")[2]


def read_json(path: Path) -> object:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


class ConfigFiles:
    def __init__(
        self,
        claude: ClaudeSettings,
        archon_home: Path,
        policy: PolicyReader = no_policy,
    ) -> None:
        self.claude = claude
        self.archon_home = archon_home
        self.policy_settings = policy
        self.projects = ProjectRegistry(claude.state_file, (claude.home, archon_home))

    def user(self) -> Source:
        return Source("user", self.claude.home, USER_RULES)

    def archon(self) -> Source:
        return Source("archon", self.archon_home, ARCHON_RULES)

    def project(self, project: Project) -> Source:
        return Source(
            f"project:{project.id}",
            project.root,
            PROJECT_RULES,
            foreign=(self.claude.home, self.archon_home),
        )

    def plugin(self, plugin: InstalledPlugin) -> Source:
        return Source(f"plugin:{plugin.id}", plugin.root, PLUGIN_RULES)

    def source(self, source_id: str) -> Source:
        if not SOURCE_ID.fullmatch(source_id):
            raise ConfigFileError("That is not a place the Config page knows.", 400)
        kind, _, rest = source_id.partition(":")
        if kind == "user":
            return self.user()
        if kind == "archon":
            return self.archon()
        if kind == "project":
            project = self.projects.by_id(rest)
            if project is not None:
                return self.project(project)
        if kind == "plugin":
            plugin = self.installed_plugin(rest)
            if plugin is not None:
                return self.plugin(plugin)
        raise ConfigFileError("That project or plugin is gone.", 404)

    def target(self, source_id: str, path: str) -> Target:
        return self.source(source_id).target(path)

    # Plugins

    def installed_plugins(self) -> list[InstalledPlugin]:
        registry = read_json(self.claude.home / "plugins" / "installed_plugins.json")
        plugins = as_dict((as_dict(registry) or {}).get("plugins")) or {}
        found: list[InstalledPlugin] = []
        for ident, raw in plugins.items():
            # Version 1 of this file held one install per plugin, version 2 a list.
            installs = [
                install
                for item in (as_list(raw) or [raw])
                if (install := as_dict(item)) is not None
            ]
            user = next(
                (i for i in installs if get_str(i, "scope") == "user"),
                installs[0] if installs else None,
            )
            path = get_str(user, "installPath")
            if not PLUGIN_ID.fullmatch(ident) or path is None:
                continue
            local = tuple(
                project
                for i in installs
                if get_str(i, "scope") == "local"
                and (project := get_str(i, "projectPath")) is not None
            )
            found.append(
                InstalledPlugin(
                    id=ident,
                    root=Path(path),
                    version=get_str(user, "version") or "",
                    updated=get_str(user, "lastUpdated"),
                    local_projects=local,
                )
            )
        return sorted(found, key=lambda p: p.id.lower())

    def synced_plugins(self) -> list[InstalledPlugin]:
        """The plugins the claude.ai sync keeps under plugins/synced/<account>/.

        They are not in installed_plugins.json, so the registry alone would hide
        a plugin that Claude Code loads.

        ASSUMPTION: each synced plugin is a folder with a .claude-plugin/plugin.json
        directly under the account's folder. That layout comes from the sync's
        staging and trash folders on this machine, where no synced plugin is
        live now, so a different layout lists nothing and breaks nothing.
        """
        base = self.claude.home / "plugins" / "synced"
        found: list[InstalledPlugin] = []
        # A leading dot marks the sync's own folders (.staging, .trash).
        for account in (a for a in folders(base) if not a.startswith(".")):
            for name in (n for n in folders(base / account) if not n.startswith(".")):
                root = base / account / name
                manifest = as_dict(read_json(root / ".claude-plugin" / "plugin.json"))
                ident = f"{name}@{SYNCED_MARKETPLACE}"
                if manifest is None or not PLUGIN_ID.fullmatch(ident):
                    continue
                found.append(
                    InstalledPlugin(
                        id=ident,
                        root=root,
                        version=get_str(manifest, "version") or "",
                        updated=None,
                        local_projects=(),
                        synced=True,
                    )
                )
        return sorted(found, key=lambda p: p.id.lower())

    def installed_plugin(self, ident: str) -> InstalledPlugin | None:
        everything = [*self.installed_plugins(), *self.synced_plugins()]
        return next((p for p in everything if p.id == ident), None)

    def marketplace_sources(self) -> dict[str, str]:
        """Each marketplace's origin, in words: a GitHub repo, a git URL, a folder."""
        known = as_dict(
            read_json(self.claude.home / "plugins" / "known_marketplaces.json")
        )
        sources: dict[str, str] = {}
        for name, value in (known or {}).items():
            source = as_dict((as_dict(value) or {}).get("source"))
            where = (
                get_str(source, "repo")
                or get_str(source, "url")
                or get_str(source, "path")
                or ""
            )
            sources[name] = where
        return sources

    def user_settings(self) -> Record:
        return as_dict(read_json(self.claude.home / "settings.json")) or {}

    def enabled_plugins(self) -> dict[str, bool]:
        enabled = as_dict(self.user_settings().get("enabledPlugins")) or {}
        return {key: value is True for key, value in enabled.items()}

    def set_plugin_enabled(self, ident: str, enabled: bool) -> None:
        """Turn a plugin on or off for every project, in ~/.claude/settings.json.

        The file is read, changed in that one key, and saved against the hash
        it was read with, so an edit Claude Code made meanwhile is never lost.
        """
        if not PLUGIN_ID.fullmatch(ident) or self.installed_plugin(ident) is None:
            raise ConfigFileError("That plugin is not installed.", 404)
        target = self.user().target("settings.json")
        current = load(target)
        text = "{}" if current is None else decode(current)
        try:
            loaded: object = json.loads(text) if text is not None else None
        except ValueError:
            loaded = None
        settings = as_dict(loaded)
        if settings is None:
            raise ConfigFileError(
                "settings.json is not a valid JSON object. Fix it on the Settings "
                "tab first.",
                409,
            )
        plugins = as_dict(settings.get("enabledPlugins"))
        if plugins is None:
            plugins = {}
            settings["enabledPlugins"] = plugins
        plugins[ident] = enabled
        ending = "\n" if current is None or current.endswith((b"\n", b"\r\n")) else ""
        content = json.dumps(settings, indent=2, ensure_ascii=False) + ending
        save(target, content, None if current is None else digest(current))
