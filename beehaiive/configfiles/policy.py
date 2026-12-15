"""Claude Code settings that Windows policy supplies through the registry.

Some hooks are registered there on purpose, so that every session sees them,
the sessions Archon starts included, and no settings.json names them. The Hooks
tab reads them so a script such as the pace gate does not look like dead code.
"""

from __future__ import annotations

import json
import sys
from collections.abc import Callable

from ..records import Record, as_dict

PolicyReader = Callable[[], Record]
# Reads one registry value of the current user: key path and value name in,
# the stored value (or None when the key or value is missing) out.
RegistryRead = Callable[[str, str], object]

POLICY_KEY = r"SOFTWARE\Policies\ClaudeCode"
POLICY_VALUE = "Settings"
POLICY_WHERE = f"HKEY_CURRENT_USER\\{POLICY_KEY}, value {POLICY_VALUE}"


def no_policy() -> Record:
    """A reader that finds no policy, for tests and for other platforms."""
    return {}


def read_registry_value(key: str, name: str) -> object:
    """One value under HKEY_CURRENT_USER, or None. The page never writes it."""
    if sys.platform != "win32":
        return None
    import winreg

    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as handle:
            value, _kind = winreg.QueryValueEx(handle, name)
    except OSError:
        return None
    return value


def settings_from(value: object) -> Record:
    """The settings object in a policy value; anything else reads as none."""
    if not isinstance(value, str):
        return {}
    try:
        return as_dict(json.loads(value)) or {}
    except ValueError:
        return {}


def registry_policy(read: RegistryRead = read_registry_value) -> Record:
    """The settings object in the user's policy key, or none where it is absent.

    ASSUMPTION: Claude Code takes this value as a settings.json object, as the
    hooks registered there on this machine show. It is the user's policy hive
    (HKCU), not an administrator's HKLM key.
    """
    return settings_from(read(POLICY_KEY, POLICY_VALUE))
