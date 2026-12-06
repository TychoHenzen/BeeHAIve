"""A throwaway copy of a workflow's pack with a draft in place of its file.

Archon's validator reads a folder of workflows through `--workflow-source`.
Handing it a copy of the pack, with the draft written over the workflow's
file, lets Archon check the draft against the commands, scripts and includes
beside it while the live file stays as it is. Claude edits a draft in such a
copy too, so it reads the same files Archon does and cannot touch the pack.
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
def draft_copy(
    path: Path, pack: Path, text: str, under: Path | None = None
) -> Generator[Path]:
    """The folder of a copy of `pack` whose file at `path` holds `text`.

    The copy goes in a new temporary folder, or in `under` when it is given,
    which is emptied first. Either way it is removed when the block ends.
    Links are copied as links, so a link in the pack never pulls another
    folder's files into the copy.
    """
    if under is None:
        with tempfile.TemporaryDirectory(
            prefix="beehaiive-draft-", ignore_cleanup_errors=True
        ) as folder:
            yield _lay_out(path, pack, text, Path(folder))
        return
    shutil.rmtree(under, ignore_errors=True)
    try:
        yield _lay_out(path, pack, text, under)
    finally:
        shutil.rmtree(under, ignore_errors=True)


def _lay_out(path: Path, pack: Path, text: str, folder: Path) -> Path:
    copy = folder / "pack"
    # ASSUMPTION: a workflow includes only workflows in its own pack, as
    # every workflow in Archon's home does today; an include from another
    # pack would be missing from the copy and fail the check.
    shutil.copytree(pack, copy, symlinks=True, ignore=_LEFT_OUT)
    target = copy / path.relative_to(pack)
    target.parent.mkdir(parents=True, exist_ok=True)
    # The text is written exactly as the editor holds it, with no line ending
    # turned into the platform's, so what Claude edits reads back unchanged.
    target.write_text(text, "utf-8", newline="")
    return copy


def changed_besides(copy: Path, pack: Path, kept: Path) -> list[str]:
    """The files in `copy`, other than `kept`, that differ from the pack's,
    as paths relative to the copy."""
    changed: list[str] = []
    for found in sorted(copy.rglob("*")):
        if found == kept or found.is_symlink() or not found.is_file():
            continue
        rel = found.relative_to(copy)
        original = pack / rel
        try:
            same = original.is_file() and original.read_bytes() == found.read_bytes()
        except OSError:
            same = False
        if not same:
            changed.append(rel.as_posix())
    return changed
