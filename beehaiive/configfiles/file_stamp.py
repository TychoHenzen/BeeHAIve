"""The size and modification time that tell when a file changed."""

from __future__ import annotations

from typing import NamedTuple


class FileStamp(NamedTuple):
    """What changes when the state file does."""

    mtime_ns: int
    size: int
