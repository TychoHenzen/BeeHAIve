"""A throwaway copy of a workflow's pack with a draft in place of its file.

Archon's validator reads a folder of workflows through `--workflow-source`.
Handing it a copy of the pack, with the draft written over the workflow's
file, lets Archon check the draft against the commands, scripts and includes
beside it while the live file stays as it is.
"""

from __future__ import annotations

import shutil
import tempfile
from collections.abc import Generator
from contextlib import contextmanager
from pathlib import Path

# Git's own files and installed packages tell the validator nothing about a
# workflow, and node_modules can be far larger than the pack itself.
_LEFT_OUT = shutil.ignore_patterns(".git", "node_modules")


@contextmanager
def draft_copy(path: Path, pack: Path, text: str) -> Generator[Path]:
    """The folder of a copy of `pack` whose file at `path` holds `text`.

    The copy is removed when the block ends. Links are copied as links, so a
    link in the pack never pulls another folder's files into the copy.
    """
    with tempfile.TemporaryDirectory(
        prefix="beehaiive-draft-", ignore_cleanup_errors=True
    ) as folder:
        copy = Path(folder) / "pack"
        # ASSUMPTION: a workflow includes only workflows in its own pack, as
        # every workflow in Archon's home does today; an include from another
        # pack would be missing from the copy and fail the check.
        shutil.copytree(pack, copy, symlinks=True, ignore=_LEFT_OUT)
        target = copy / path.relative_to(pack)
        target.parent.mkdir(parents=True, exist_ok=True)
        # The text is written as the editor holds it; line endings do not
        # change what the validator finds.
        target.write_text(text, "utf-8")
        yield copy
