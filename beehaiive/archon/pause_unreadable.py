"""The refusal Pause and Resume give for a pause record they cannot read."""

from __future__ import annotations

from pathlib import Path


class PauseUnreadable(RuntimeError):
    """The pause record exists but cannot be read, or holds no binding.

    Pause and Resume change nothing then: overwriting or removing the file
    would lose the list of tasks Resume has to turn back on. `message` is
    written for the person.
    """

    def __init__(self, path: Path) -> None:
        self.message = (
            f"BeeHAIve cannot read the pause record at {path}, so it switched "
            "nothing and left the file as it is. Repair the file and try "
            "again. Deleting it also ends the pause, but then nothing records "
            "which bindings to turn back on, so switch those on yourself."
        )
        super().__init__(self.message)
