"""The file that keeps a trigger pause. Triggers count as paused exactly while
it exists. It is BeeHAIve's own file, outside Archon's folders."""

from __future__ import annotations

import json
import os
import threading
from collections.abc import Iterable
from pathlib import Path

from ..records import as_dict, as_list, get_str
from .pause import Pause
from .pause_unreadable import PauseUnreadable
from .triggers import NAME


def default_pause_path() -> Path:
    # ASSUMPTION: the record belongs with the user's Task Scheduler tasks, not
    # with one checkout, since every BeeHAIve checkout drives the same tasks.
    # %LOCALAPPDATA% is per user and survives the restart the pause is for.
    base = os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local"
    return Path(base) / "BeeHAIve" / "trigger-pause.json"


class PauseRecord:
    """The pause file. Reads need no lock: a write replaces the whole file."""

    def __init__(self, path: Path) -> None:
        self.path = path
        # Held across a whole pause, resume or forget, Task Scheduler call
        # included, so two of them never interleave their reads and writes.
        self.lock = threading.Lock()

    def read(self) -> Pause | None:
        """The pause, or None when triggers are not paused. A file that does
        not parse, or cannot be read, still means paused, with nothing to
        turn back on."""
        try:
            return self.load()
        except PauseUnreadable:
            return Pause((), None)

    def load(self) -> Pause | None:
        """The pause, or None when there is no file. Raises PauseUnreadable
        for a file BeeHAIve did not write as it is: one it cannot read or
        parse, or one that names no binding, since BeeHAIve removes the file
        rather than write a pause of none."""
        try:
            text = self.path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return None
        except OSError as error:
            raise PauseUnreadable(self.path) from error
        pause = _parsed(text)
        if pause is None:
            raise PauseUnreadable(self.path)
        return pause

    def write(self, pause: Pause) -> None:
        """Keep the pause, or remove the file when it holds no binding."""
        if not pause.names:
            self.path.unlink(missing_ok=True)
            return
        self.path.parent.mkdir(parents=True, exist_ok=True)
        document = {"names": list(pause.names), "since": pause.since}
        partial = self.path.with_name(self.path.name + ".partial")
        partial.write_text(json.dumps(document, indent=2), encoding="utf-8")
        os.replace(partial, self.path)

    def forget(self, names: Iterable[str]) -> None:
        """Drop bindings someone switched off during the pause, so Resume
        leaves them off."""
        dropped = set(names)
        with self.lock:
            pause = self.read()
            if pause is None or not dropped & set(pause.names):
                return
            self.write(pause.without(dropped))


def _parsed(text: str) -> Pause | None:
    """The pause the text holds, or None when it names no binding."""
    try:
        loaded: object = json.loads(text)
    except ValueError:
        return None
    document = as_dict(loaded) or {}
    names = _names(as_list(document.get("names")))
    if not names:
        return None
    return Pause(tuple(names), get_str(document, "since"))


def _names(items: Iterable[object]) -> list[str]:
    valid = (item for item in items if isinstance(item, str) and NAME.fullmatch(item))
    return list(dict.fromkeys(valid))
