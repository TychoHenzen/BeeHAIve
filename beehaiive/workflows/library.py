"""The workflow files in Archon's home, and the map of each one.

Archon discovers the global workflows under `<home>/workflows`, where packs
such as dod-guard keep one folder per workflow beside their scripts. Each file
is parsed once and parsed again only when it changes on disk.
"""

from __future__ import annotations

import hashlib
import os
from dataclasses import dataclass
from pathlib import Path

from ..archon.settings import read_json_object
from ..records import Record, as_dict, as_list
from .checks import check
from .nodes import Place, build_node
from .scripts import ScriptReader
from .spans import Parsed, Span, parse

# Folders that hold no workflows: test fixtures, generated types, tooling.
_SKIPPED = frozenset(
    {"fixtures", ".shared", "node_modules", ".git", "scripts", "commands"}
)
_MANIFEST = "archon-plugin.json"
MAX_BYTES = 1024 * 1024


@dataclass(frozen=True)
class _Read:
    """A workflow file as read: kept until the file changes on disk."""

    name: str
    text: str
    digest: str
    parsed: Parsed


@dataclass(frozen=True)
class Entry:
    path: Path
    name: str
    text: str
    digest: str
    parsed: Parsed
    pack: Path
    pack_name: str
    entrypoint: bool


def _includes(nodes: object) -> list[str]:
    found: list[str] = []
    for item in as_list(nodes):
        node = as_dict(item) or {}
        target = node.get("include")
        if isinstance(target, str):
            found.append(target)
        found += _includes((as_dict(node.get("loop_group")) or {}).get("nodes"))
    return found


def first_paragraph(text: object) -> str:
    return (
        text.strip().split("\n\n")[0].replace("\n", " ")
        if isinstance(text, str)
        else ""
    )


class WorkflowLibrary:
    def __init__(self, home: Path) -> None:
        self.root = home / "workflows"
        self._scripts = ScriptReader(self.root)
        self._kept: dict[Path, tuple[tuple[int, int], _Read | None]] = {}
        self._manifests: dict[Path, tuple[tuple[int, int], Record | None]] = {}

    def _files(self) -> list[Path]:
        found: list[Path] = []
        for folder, dirs, files in os.walk(self.root):
            dirs[:] = sorted(d for d in dirs if d not in _SKIPPED)
            for name in sorted(files):
                if name.endswith((".yaml", ".yml")) and not name.endswith(
                    ".stubs.yaml"
                ):
                    found.append(Path(folder) / name)
        return found

    def _pack(self, path: Path) -> tuple[Path, str, bool]:
        """The folder $PACK_DIR names for a workflow, the pack's name, and
        whether the pack's manifest lists the workflow as an entrypoint."""
        for folder in path.parents:
            if not folder.is_relative_to(self.root) or folder == self.root:
                break
            manifest = self._manifest(folder / _MANIFEST)
            if manifest is not None:
                listed = as_dict(manifest.get("entrypoints")) or {}
                rel = path.relative_to(folder).as_posix()
                name = manifest.get("name")
                return (
                    folder,
                    name if isinstance(name, str) else folder.name,
                    rel in listed.values(),
                )
        # ASSUMPTION: a workflow outside any pack resolves $PACK_DIR to its own
        # folder, which is where its scripts would sit.
        return path.parent, "", False

    def _manifest(self, path: Path) -> Record | None:
        """A pack manifest, read again only when it changes on disk."""
        try:
            stat = path.stat()
        except OSError:
            return None
        key = (stat.st_mtime_ns, stat.st_size)
        kept = self._manifests.get(path)
        if kept is None or kept[0] != key:
            kept = (key, read_json_object(path))
            self._manifests[path] = kept
        return kept[1]

    def _read(self, path: Path) -> _Read | None:
        try:
            stat = path.stat()
        except OSError:
            return None
        key = (stat.st_mtime_ns, stat.st_size)
        kept = self._kept.get(path)
        if kept is not None and kept[0] == key:
            return kept[1]
        read = None
        if stat.st_size <= MAX_BYTES:
            try:
                raw = path.read_bytes()
                text = raw.decode("utf-8-sig")
            except (OSError, UnicodeDecodeError):
                raw, text = b"", None
            if text is not None:
                parsed = parse(text)
                read = _Read(
                    name=_name(parsed, path),
                    text=text,
                    digest=hashlib.sha256(raw).hexdigest(),
                    parsed=parsed,
                )
        self._kept[path] = (key, read)
        return read

    def _entry(self, path: Path) -> Entry | None:
        read = self._read(path)
        if read is None:
            return None
        # The pack's manifest can change while the workflow file does not, so
        # where the workflow sits in its pack is worked out on every read.
        pack, pack_name, entrypoint = self._pack(path)
        return Entry(
            path=path,
            name=read.name,
            text=read.text,
            digest=read.digest,
            parsed=read.parsed,
            pack=pack,
            pack_name=pack_name,
            entrypoint=entrypoint,
        )

    def entries(self) -> list[Entry]:
        found: dict[str, Entry] = {}
        for path in self._files():
            entry = self._entry(path)
            # ASSUMPTION: two files with one name is a mistake Archon reports;
            # the page shows the first in path order.
            if entry is not None:
                found.setdefault(entry.name, entry)
        return list(found.values())

    def catalog(self) -> list[Record]:
        entries = self.entries()
        includes = {
            e.name: _includes((e.parsed.data or {}).get("nodes")) for e in entries
        }
        rows: list[Record] = []
        for entry in entries:
            data = entry.parsed.data or {}
            rows.append(
                {
                    "name": entry.name,
                    "description": first_paragraph(data.get("description")),
                    "source": "global",
                    "file": self.rel(entry.path),
                    "pack": entry.pack_name,
                    "entrypoint": entry.entrypoint,
                    "includes": sorted(set(includes[entry.name])),
                    "includedBy": sorted(
                        n for n, inc in includes.items() if entry.name in inc
                    ),
                    "error": entry.parsed.error,
                }
            )
        return rows

    def rel(self, path: Path) -> str:
        """A path as the page shows it: relative to the workflows folder."""
        return path.relative_to(self.root).as_posix()

    def find(self, name: str) -> Entry | None:
        return _named(self.entries(), name)

    def included_by(self, name: str) -> list[str]:
        """The workflows whose nodes include the workflow named `name`."""
        return _included_by(self.entries(), name)

    def map(self, name: str) -> Record | None:
        entries = self.entries()
        entry = _named(entries, name)
        if entry is None:
            return None
        return self._mapped(entry, entry.text, entry.parsed, entries)

    def draft_map(self, name: str, text: str) -> Record | None:
        """The map a draft of a workflow's file would have, for the editor's
        live preview. Its hash stays the file's own, the one a save starts from.
        """
        entries = self.entries()
        entry = _named(entries, name)
        if entry is None:
            return None
        return self._mapped(entry, text, parse(text), entries)

    def _mapped(
        self, entry: Entry, text: str, parsed: Parsed, entries: list[Entry]
    ) -> Record:
        place = Place(entry.path, entry.pack, self.root, tuple(text.splitlines()))
        mapped = workflow_map(parsed.data or {}, parsed.spans, place, self._scripts)
        return mapped | {
            "name": _name(parsed, entry.path),
            "source": "global",
            "file": self.rel(entry.path),
            "pack": entry.pack_name,
            "entrypoint": entry.entrypoint,
            "includedBy": _included_by(entries, entry.name),
            "hash": entry.digest,
            "error": parsed.error,
        }


def _named(entries: list[Entry], name: str) -> Entry | None:
    return next((e for e in entries if e.name == name), None)


def _included_by(entries: list[Entry], name: str) -> list[str]:
    return sorted(
        e.name for e in entries if name in _includes((e.parsed.data or {}).get("nodes"))
    )


def _name(parsed: Parsed, path: Path) -> str:
    """The name Archon's own loader gives a workflow: its `name`, else the
    file's name without the extension."""
    name = parsed.data.get("name") if parsed.data else None
    return name if isinstance(name, str) and name else path.stem


def workflow_map(
    data: Record, spans: tuple[Span, ...], place: Place, scripts: ScriptReader | None
) -> Record:
    """The map of one workflow's definition, from its file or from the copy
    Archon serves (with no spans and no file, so no comments or scripts)."""
    raw_nodes = [as_dict(n) or {} for n in as_list(data.get("nodes"))]
    nodes = [
        build_node(node, spans[at] if at < len(spans) else None, place, scripts)
        for at, node in enumerate(raw_nodes)
    ]
    returns = data.get("returns")
    inputs = as_dict(data.get("inputs")) or {}
    return {
        "description": data.get("description")
        if isinstance(data.get("description"), str)
        else "",
        "model": data.get("model") if isinstance(data.get("model"), str) else "",
        "returns": returns if isinstance(returns, str) else "",
        "inputs": [
            {
                "name": key,
                "description": str((as_dict(value) or {}).get("description") or ""),
                "default": (as_dict(value) or {}).get("default"),
            }
            for key, value in inputs.items()
        ],
        "nodes": nodes,
        "checks": check(nodes, returns if isinstance(returns, str) else ""),
    }
