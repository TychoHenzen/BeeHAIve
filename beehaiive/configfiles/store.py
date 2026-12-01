"""Read, save and delete one configuration file without losing anyone's edit.

Claude Code, its memory writer and Archon rewrite some of these files while
sessions run. Every read therefore returns a hash of the bytes on disk, and a
save or delete must name the hash it started from; a file that changed since
is refused with 409 and the current hash, so the page can offer a choice.

A save keeps the file's line endings and byte-order mark, because hook scripts
with CRLF line endings break bash, and its permissions, so a hook script stays
executable. It replaces the file in one step so a reader never sees half of it.
"""

from __future__ import annotations

import codecs
import hashlib
import json
import logging
import os
import re
import stat
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

import yaml

from ..records import Record
from .sources import ConfigFileError, ConflictError, Target

logger = logging.getLogger(__name__)

MAX_BYTES = 2_000_000
MASK = "********"
# A .env line that sets a name, exported or not; the value may be empty.
ASSIGNMENT = re.compile(r"(\s*(?:export\s+)?[A-Za-z_][A-Za-z0-9_.]*\s*=\s*)(\S.*)?")
# A NAME=value inside a comment, such as a value someone turned off.
COMMENTED = re.compile(r"(\b[A-Za-z_][A-Za-z0-9_]*\s*=\s*)\S.*")
QUOTES = "\"'`"
OBJECT_KINDS = frozenset({"settings", "mcp", "plugin-manifest"})
REPLACE_ATTEMPTS = 5


def digest(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def load(target: Target) -> bytes | None:
    """The file's bytes, or None when it does not exist yet."""
    try:
        with target.absolute.open("rb") as handle:
            return handle.read(MAX_BYTES + 1)
    except FileNotFoundError:
        return None
    except OSError as error:
        logger.warning("Could not read %s: %s", target.absolute, error)
        raise ConfigFileError("BeeHAIve could not read that file.", 500) from error


def decode(data: bytes) -> str | None:
    """The text of a UTF-8 file without its byte-order mark, or None if binary."""
    if b"\x00" in data:
        return None
    try:
        return data.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None


def mask_env(text: str) -> str:
    """The .env text with every value hidden; names and comments stay.

    A quoted value can run over several lines (a private key, say), so every
    line up to its closing quote is hidden whole. So is any other line that is
    not a name, a comment or blank: it can only be part of a value.
    """
    out: list[str] = []
    open_quote: str | None = None
    for raw in text.split("\n"):
        line = raw.removesuffix("\r")
        ending = raw[len(line) :]
        if open_quote is not None:
            out.append(MASK + ending)
            if _closes(line, open_quote):
                open_quote = None
            continue
        assignment = ASSIGNMENT.fullmatch(line)
        if not line.strip():
            out.append(raw)
        elif line.lstrip().startswith("#"):
            hidden = COMMENTED.sub(lambda m: m.group(1) + MASK, line, count=1)
            out.append(hidden + ending)
        elif assignment is None:
            out.append(MASK + ending)
        else:
            value = assignment.group(2) or ""
            if value and value[0] in QUOTES and not _closes(value[1:], value[0]):
                open_quote = value[0]
            out.append(assignment.group(1) + (MASK if value else "") + ending)
    return "\n".join(out)


def _closes(text: str, quote: str) -> bool:
    """Whether text holds the quote that ends a value; an escaped one does not."""
    return re.search(rf"(?<!\\){re.escape(quote)}", text) is not None


def view(target: Target) -> Record:
    data = load(target)
    content, editable, reason = "", target.editable, target.reason
    if data is not None and len(data) > MAX_BYTES:
        editable, reason = False, "The file is too large to edit here."
    elif data is not None:
        text = decode(data)
        if text is None:
            editable, reason = False, "The Config page edits only UTF-8 text files."
        else:
            content = mask_env(text) if target.kind == "archon-env" else text
    return {
        "source": target.source,
        "path": target.path,
        "absolute": str(target.absolute),
        "kind": target.kind,
        "format": target.format,
        "exists": data is not None,
        "content": content,
        "hash": None if data is None else digest(data),
        "editable": editable,
        "deletable": target.deletable and data is not None,
        "reason": reason,
        "warning": target.warning,
    }


def check(target: Target, content: str) -> None:
    """Refuse text that would break the program reading this file."""
    if target.format == "json":
        try:
            loaded: object = json.loads(content)
        except json.JSONDecodeError as error:
            raise ConfigFileError(
                f"This is not valid JSON (line {error.lineno}, column {error.colno}).",
                400,
            ) from error
        if target.kind in OBJECT_KINDS and not isinstance(loaded, dict):
            raise ConfigFileError("This file must hold one JSON object.", 400)
    elif target.format == "yaml":
        try:
            yaml.safe_load(content)
        except yaml.YAMLError as error:
            mark = getattr(error, "problem_mark", None)
            where = (
                f" (line {mark.line + 1}, column {mark.column + 1})"
                if isinstance(mark, yaml.Mark)
                else ""
            )
            raise ConfigFileError(f"This is not valid YAML{where}.", 400) from error


def encode(content: str, like: bytes | None) -> bytes:
    """The bytes to write, with the line endings and BOM the file had."""
    text = content.replace("\r\n", "\n")
    if like is not None and b"\r\n" in like:
        text = text.replace("\n", "\r\n")
    data = text.encode("utf-8")
    if like is not None and like.startswith(codecs.BOM_UTF8):
        data = codecs.BOM_UTF8 + data
    return data


def _expect(current: bytes | None, base_hash: str | None) -> None:
    if base_hash is None and current is not None:
        raise ConflictError("A file with that name already exists.", digest(current))
    if base_hash is not None and current is None:
        raise ConflictError("The file was deleted since you opened it.", None)
    if base_hash is not None and current is not None and digest(current) != base_hash:
        raise ConflictError(
            "The file changed on disk since you opened it.", digest(current)
        )


def save(target: Target, content: str, base_hash: str | None) -> str:
    """Write content over the file the editor loaded, and return the new hash.

    base_hash is None to create a file that must not exist yet.
    """
    if not target.editable:
        raise ConfigFileError(target.reason or "This file is read-only here.", 403)
    current = load(target)
    _expect(current, base_hash)
    if current is not None and len(current) > MAX_BYTES:
        raise ConfigFileError("The file is too large to edit here.", 413)
    if current is not None and decode(current) is None:
        raise ConfigFileError("The Config page edits only UTF-8 text files.", 415)
    check(target, content)
    data = encode(content, current)
    if len(data) > MAX_BYTES:
        raise ConfigFileError("That is too much text for one file.", 413)
    _replace(target, data, current)
    return digest(data)


def delete(target: Target, base_hash: str) -> None:
    if not target.deletable:
        raise ConfigFileError("The Config page does not delete this file.", 403)
    current = load(target)
    if current is None:
        raise ConfigFileError("The file is already gone.", 404)
    _expect(current, base_hash)
    _retry(lambda: target.absolute.unlink())


def _mode(path: Path) -> int:
    """The permission bits a saved file gets: the ones it had before.

    The owner's write bit always stays on. Windows maps a missing write bit to
    the read-only flag, and a read-only temporary file could not be removed
    when the swap fails.
    """
    try:
        return stat.S_IMODE(path.stat().st_mode) | stat.S_IWUSR
    except FileNotFoundError:
        # ASSUMPTION: rw-r--r-- suits a new file. The umask can only be read by
        # setting it, which is process-wide and races the server's other threads.
        return 0o644


def _write_failed(target: Target, error: OSError) -> ConfigFileError:
    logger.warning("Could not write beside %s: %s", target.absolute, error)
    return ConfigFileError("BeeHAIve could not write that file.", 500)


def _replace(target: Target, data: bytes, expected: bytes | None) -> None:
    folder = target.absolute.parent
    try:
        folder.mkdir(parents=True, exist_ok=True)
        handle, temporary = tempfile.mkstemp(
            dir=folder, prefix=f".{target.absolute.name}.", suffix=".beehaiive"
        )
    except OSError as error:
        raise _write_failed(target, error) from error
    try:
        try:
            with os.fdopen(handle, "wb") as file:
                file.write(data)
            # mkstemp makes the file rw------- whatever the old one was, and a
            # hook script that lost its execute bit would stop running.
            os.chmod(temporary, _mode(target.absolute))
        except OSError as error:
            raise _write_failed(target, error) from error
        # Look once more right before the swap: another writer may have saved
        # while this request was checking and encoding.
        now = load(target)
        if now != expected:
            raise ConflictError(
                "The file changed on disk while saving.",
                None if now is None else digest(now),
            )
        _retry(lambda: os.replace(temporary, target.absolute))
    finally:
        Path(temporary).unlink(missing_ok=True)


def _retry(action: Callable[[], object]) -> None:
    """Run action, retrying while another program holds the file open."""
    for attempt in range(REPLACE_ATTEMPTS):
        try:
            action()
            return
        except PermissionError as error:
            if attempt == REPLACE_ATTEMPTS - 1:
                raise ConfigFileError(
                    "Another program has the file open. Try again in a moment.", 423
                ) from error
            time.sleep(0.1 * (attempt + 1))
        except OSError as error:
            logger.warning("A configuration file change failed: %s", error)
            raise ConfigFileError(
                "BeeHAIve could not change that file.", 500
            ) from error
