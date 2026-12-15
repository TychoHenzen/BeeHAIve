"""The Hooks tab: every hook in effect, and the script files they run."""

from __future__ import annotations

import re
from collections.abc import Sequence
from typing import NamedTuple

from ..records import Record, as_dict, as_list, dig, get_str
from .entries import entry, found, group, listing, static
from .policy import POLICY_WHERE
from .scopes import plugin_sources, project_sources
from .sources import Source, Target
from .walking import walk
from .workspace import ConfigFiles, read_json

NOTE = (
    "A hook opens the settings file that declares it. Edit the hooks "
    "block there; the scripts it runs are listed last."
)


class SettingsFile(NamedTuple):
    """A settings file that can declare hooks, and the title of its group."""

    title: str
    source: Source
    path: str


class HookFields(NamedTuple):
    """What an entry shows of one hook, whether it sits in a file or a policy."""

    title: str
    action: str
    badges: list[str]
    # The text that locates the hook in its file.
    find: str


def hook_fields(event: str, matcher: object, hook: object) -> HookFields:
    pattern = get_str(as_dict(matcher), "matcher") or ""
    record = as_dict(hook)
    kind = get_str(record, "type") or "command"
    command = get_str(record, "command")
    # A hook may give its program in "command" and its arguments in "args", so
    # the script it runs is named only in the arguments.
    args = [a for a in as_list((record or {}).get("args")) if isinstance(a, str)]
    action = (
        " ".join([command, *args])
        if command
        else get_str(record, "prompt") or get_str(record, "url") or ""
    )
    timeout = (record or {}).get("timeout")
    # No matcher, or "*", fires on every occurrence of the event, which is not
    # always a tool call (SessionStart, Stop, ...).
    narrowed = pattern not in ("", "*")
    return HookFields(
        f"{event} - {pattern}" if narrowed else event,
        action,
        [kind, f"timeout {timeout}s" if isinstance(timeout, int) else ""],
        # With arguments, the script sits in them and the program alone is too vague.
        args[-1] if args else command or action,
    )


def hook_entry(event: str, matcher: object, hook: object, target: Target) -> Record:
    """The entry for one hook command under an event and matcher."""
    fields = hook_fields(event, matcher, hook)
    return entry(
        target,
        fields.title,
        fields.action,
        fields.badges,
        find=fields.find,
        event=event,
    )


def _each_hook(hooks: object) -> list[tuple[str, object, object]]:
    return [
        (event, matcher, hook)
        for event, matchers in (as_dict(hooks) or {}).items()
        for matcher in as_list(matchers)
        for hook in as_list(dig(matcher, "hooks"))
    ]


def hook_entries(hooks: object, target: Target) -> list[Record]:
    """One entry per hook command in a settings-style "hooks" object."""
    return [hook_entry(*item, target) for item in _each_hook(hooks)]


def policy_entries(hooks: object) -> list[Record]:
    """Entries for hooks that Windows policy registers, which no file holds."""
    entries: list[Record] = []
    for event, matcher, hook in _each_hook(hooks):
        fields = hook_fields(event, matcher, hook)
        shown = static(fields.title, fields.action, "hook", fields.badges)
        entries.append({**shown, "event": event})
    return entries


def hooks(files: ConfigFiles) -> Record:
    groups = _settings_groups(files) + _policy_groups(files) + _plugin_groups(files)
    groups.append(_script_group(files, groups))
    return listing("hooks", groups, [NOTE])


def _policy_groups(files: ConfigFiles) -> list[Record]:
    """The hooks Windows policy registers, so their scripts show where they run."""
    return [
        group(
            "policy:registry",
            "Windows policy",
            policy_entries(dig(files.policy_settings(), "hooks")),
            detail=f"{POLICY_WHERE}. Read-only here: change it in the registry.",
        )
    ]


def _settings_files(files: ConfigFiles) -> list[SettingsFile]:
    user = files.user()
    found_files = [
        SettingsFile("Your settings", user, "settings.json"),
        SettingsFile("Your local settings", user, "settings.local.json"),
    ]
    for project, source in project_sources(files):
        found_files.append(SettingsFile(project.label, source, ".claude/settings.json"))
        found_files.append(
            SettingsFile(
                f"{project.label} (local)", source, ".claude/settings.local.json"
            )
        )
    return found_files


def _settings_groups(files: ConfigFiles) -> list[Record]:
    return [
        group(
            f"{item.source.id}:{item.path}",
            item.title,
            hook_entries(dig(read_json(target.absolute), "hooks"), target),
            detail=str(target.absolute),
            open_=item.source.id == "user",
        )
        for item in _settings_files(files)
        for target in found(item.source, [item.path])
    ]


def _plugin_groups(files: ConfigFiles) -> list[Record]:
    return [
        group(
            source.id,
            f"Plugin {plugin.name}",
            [
                e
                for t in found(source, ["hooks/hooks.json"])
                for e in hook_entries(dig(read_json(t.absolute), "hooks"), t)
            ],
            detail=f"{plugin.id} {plugin.version}",
        )
        for plugin, source in plugin_sources(files)
    ]


def _script_group(files: ConfigFiles, groups: Sequence[Record]) -> Record:
    user = files.user()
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
    return group("user:hooks", "Hook scripts", scripts, detail=str(user.root / "hooks"))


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
