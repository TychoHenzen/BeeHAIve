"""Which files the Config page may open, and whether it may change them.

A source is a folder with a fixed list of rules. A rule matches a relative
path by its segments (`*` within one segment, `**` across any number) and says
what the file is and whether the page may save or delete it. The first rule
that matches wins, and a rule with no kind hides the file.
"""

from __future__ import annotations

import fnmatch
import re
from collections.abc import Sequence
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from .project import inside

SOURCE_ID = re.compile(
    r"user|archon|project:[0-9a-f]{12}|plugin:[A-Za-z0-9._-]{1,80}@[A-Za-z0-9._-]{1,80}"
)
# One path segment: no separators, no characters Windows refuses, no control
# characters. A trailing dot or space is refused too, because Windows drops it
# and the name would then mean a different file.
SEGMENT = re.compile(r"[^\x00-\x1f<>:\"|?*\\/]{1,255}")
MAX_DEPTH = 12

FORMATS = {
    ".md": "markdown",
    ".json": "json",
    ".yaml": "yaml",
    ".yml": "yaml",
    ".py": "python",
    ".sh": "shell",
    ".ps1": "powershell",
    ".js": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".toml": "toml",
}


class ConfigFileError(Exception):
    """A refusal the page shows as it is. `message` is written for a person."""

    def __init__(self, message: str, status: int) -> None:
        super().__init__(message)
        self.message = message
        self.status = status


class ConflictError(ConfigFileError):
    """The file on disk is not the one the editor loaded."""

    def __init__(self, message: str, current: str | None) -> None:
        super().__init__(message, 409)
        self.current = current


@dataclass(frozen=True)
class Rule:
    pattern: tuple[str, ...]
    kind: str | None
    editable: bool = True
    deletable: bool = False
    # Why the file is read-only, for a person.
    reason: str = ""
    # What a save does beyond the file itself, for a person.
    warning: str = ""

    @cached_property
    def segments(self) -> tuple[re.Pattern[str] | None, ...]:
        """Each segment as a regular expression; None stands for `**`."""
        return tuple(
            None if part == "**" else re.compile(fnmatch.translate(part), re.I)
            for part in self.pattern
        )


def matches(pattern: Sequence[re.Pattern[str] | None], parts: Sequence[str]) -> bool:
    if not pattern:
        return not parts
    head, rest = pattern[0], pattern[1:]
    if head is None:
        return any(matches(rest, parts[i:]) for i in range(len(parts) + 1))
    return bool(parts) and head.match(parts[0]) is not None and matches(rest, parts[1:])


@dataclass(frozen=True)
class Target:
    """One file a rule allows, at a path known to lie inside its source."""

    source: str
    path: str
    absolute: Path
    kind: str
    editable: bool
    deletable: bool
    reason: str
    warning: str = ""

    @property
    def format(self) -> str:
        return FORMATS.get(self.absolute.suffix.lower(), "text")


@dataclass(frozen=True)
class Source:
    id: str
    root: Path
    rules: tuple[Rule, ...]
    # Folders under root that another source owns, such as ~/.claude inside a
    # project that is the home folder.
    foreign: tuple[Path, ...] = ()

    @cached_property
    def resolved_root(self) -> Path:
        return self.root.resolve()

    @cached_property
    def resolved_foreign(self) -> tuple[Path, ...]:
        return tuple(folder.resolve() for folder in self.foreign)

    def rule_for(self, parts: Sequence[str]) -> Rule | None:
        return next(
            (rule for rule in self.rules if matches(rule.segments, parts)), None
        )

    def target(self, path: str) -> Target:
        parts = tuple(path.split("/"))
        if len(parts) > MAX_DEPTH or not all(_plain(part) for part in parts):
            raise ConfigFileError("That is not a file the Config page shows.", 400)
        rule = self.rule_for(parts)
        if rule is None or rule.kind is None:
            raise ConfigFileError("The Config page does not show that file.", 404)
        root = self.resolved_root
        absolute = root.joinpath(*parts)
        # resolve() follows links, so a link that leads out of the source fails.
        resolved = absolute.resolve()
        if not inside(resolved, root) or resolved == root:
            raise ConfigFileError(
                "This file is a link to a place outside its folder. The Config "
                "page does not follow such links.",
                404,
            )
        if any(inside(resolved, folder) for folder in self.resolved_foreign):
            raise ConfigFileError("The Config page does not show that file.", 404)
        if absolute.exists() and not absolute.is_file():
            raise ConfigFileError("That is a folder, not a file.", 400)
        return Target(
            source=self.id,
            path="/".join(parts),
            absolute=absolute,
            kind=rule.kind,
            editable=rule.editable,
            deletable=rule.deletable,
            reason=rule.reason,
            warning=rule.warning,
        )

    def find(self, path: str) -> Target | None:
        """The target at path, or None where the rules hide or refuse it."""
        try:
            return self.target(path)
        except ConfigFileError:
            return None


def _plain(part: str) -> bool:
    return (
        bool(SEGMENT.fullmatch(part))
        and part not in (".", "..")
        and part == part.rstrip(" .")
    )


HIDDEN = (
    Rule(("**", ".git", "**"), None),
    Rule(("**", "node_modules", "**"), None),
    Rule(("**", "__pycache__", "**"), None),
    Rule(("**", ".pytest_cache", "**"), None),
)
SKIPPED_FOLDERS = frozenset({".git", "node_modules", "__pycache__", ".pytest_cache"})

SYNCED_REASON = (
    "The claude.ai skill sync writes this folder and replaces what is here, "
    "so change the skill on claude.ai."
)
ENV_REASON = (
    "This file holds secrets, so the page hides every value. Edit it in a text editor."
)
LIVE_WARNING = (
    "This is Archon's live install and archon-home's git checkout. A save "
    "takes effect on the next run, is not committed, and skips archon-home's "
    "usual worktree and pull request."
)
PLUGIN_REASON = (
    "An installed plugin. Claude Code replaces these files when the plugin "
    "updates, so change the plugin's source and publish it."
)

USER_RULES = HIDDEN + (
    Rule(("skills", ".trash", "**"), None),
    # The claude.ai skill sync stages each round's copy here and leaves it behind
    # when a round fails, so it would list every synced skill again.
    Rule(("skills", "synced", "**", ".staging", "**"), None),
    Rule(("CLAUDE.md",), "instructions"),
    Rule(("rules", "*.md"), "rule", deletable=True),
    Rule(("settings.json",), "settings"),
    Rule(("settings.local.json",), "settings"),
    # Its own kind: a save checks only that it is JSON, not that it is an object.
    Rule(("keybindings.json",), "keybindings"),
    Rule(("agents", "*.md"), "agent", deletable=True),
    Rule(("commands", "**", "*.md"), "command", deletable=True),
    Rule(("skills", "synced", "**"), "skill", editable=False, reason=SYNCED_REASON),
    Rule(("skills", "*", "**", "*"), "skill"),
    Rule(("hooks", "**", "*"), "hook-script"),
    Rule(("projects", "*", "memory", "MEMORY.md"), "memory-index"),
    Rule(("projects", "*", "memory", "*.md"), "memory", deletable=True),
)

ARCHON_RULES = HIDDEN + (
    Rule(("config.yaml",), "archon-config"),
    Rule((".env",), "archon-env", editable=False, reason=ENV_REASON),
    Rule(("workflows", "**", "*"), "workflow", warning=LIVE_WARNING),
)

PROJECT_RULES = HIDDEN + (
    Rule(("CLAUDE.md",), "instructions"),
    Rule(("CLAUDE.local.md",), "instructions"),
    Rule(("AGENTS.md",), "instructions"),
    Rule((".claude", "CLAUDE.md"), "instructions"),
    Rule((".claude", "rules", "*.md"), "rule", deletable=True),
    Rule((".claude", "settings.json"), "settings"),
    Rule((".claude", "settings.local.json"), "settings"),
    Rule((".mcp.json",), "mcp"),
    Rule((".claude", "skills", "*", "**", "*"), "skill"),
    Rule((".claude", "agents", "*.md"), "agent", deletable=True),
    Rule((".claude", "commands", "**", "*.md"), "command", deletable=True),
    Rule((".archon", "config.yaml"), "archon-config"),
    Rule((".archon", "workflows", "**", "*"), "workflow"),
    Rule((".archon", "commands", "**", "*"), "workflow"),
)

PLUGIN_RULES = HIDDEN + tuple(
    Rule(pattern, kind, editable=False, reason=PLUGIN_REASON)
    for pattern, kind in (
        ((".claude-plugin", "*.json"), "plugin-manifest"),
        (("skills", "**", "*"), "skill"),
        (("agents", "**", "*.md"), "agent"),
        (("commands", "**", "*.md"), "command"),
        (("hooks", "**", "*"), "hook-script"),
        ((".mcp.json",), "mcp"),
        (("README.md",), "readme"),
    )
)
