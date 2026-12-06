"""What a node's script does, read from the script itself.

A bash node in the dod-guard packs calls a script as
`node "$PACK_DIR/<path>.mjs" <command> --flag=...`. The script hands each
command to a function through its runCli table, or, with no table, its
top-level code runs one (scriptmodule.py reads which). So a node's command
leads to a function, and the comment above that function says what the
command does. Nothing here runs a script: it reads the text, and a script it
cannot follow just shows less.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from pathlib import Path

from .commandtable import Handler
from .scriptmodule import Function, Module, read_module

# The script a node runs and the command it names. The command sits on the
# script's own line, so a script run with no command never takes the first
# word of the next line as one.
_CALL = re.compile(
    r"""\b(?:node|bun|deno)\s+(?:run\s+)?["']?\$\{?PACK_DIR\}?/([^"'\s]+)["']?"""
    r"""(?:[ \t]+([A-Za-z][\w-]*))?"""
)
# Any name a function mentions, so a dependency handed over in an object
# (`const DEPS = { launch }`, then `deps.launch()`) is still followed.
_NAMES = re.compile(r"(?<![\w$.'\"])([A-Za-z_$][\w$]*)(?![\w$'\"])")
# A workflow a script starts: ["workflow", "run", "<name>"] or a shell line.
_STARTS = re.compile(
    r"""["']workflow["']\s*,\s*["']run["']\s*,\s*["']([A-Za-z0-9][\w.-]*)["']"""
    r"""|archon\s+workflow\s+run\s+["']?([A-Za-z0-9][\w.-]*)"""
)
_MAX_BYTES = 512 * 1024
# How many calls deep a search for started workflows follows.
_DEPTH = 5


@dataclass(frozen=True)
class ScriptDoc:
    """What one script call does. `file` is relative to the workflows folder.
    `handler` is the command table's own code for the command when the table
    writes out a body of its own, and "" otherwise."""

    file: str
    command: str | None
    function: str | None
    line: int | None
    header: str
    doc: str
    code: str
    handler: str
    starts: tuple[str, ...]


def started_in(text: str) -> set[str]:
    """The workflows a piece of script or shell text starts by name."""
    return {a or b for a, b in _STARTS.findall(text)}


class ScriptReader:
    def __init__(self, root: Path) -> None:
        self._root = root.resolve()
        self._modules: dict[Path, tuple[tuple[int, int], Module | None]] = {}

    def call(self, text: str, pack: Path) -> ScriptDoc | None:
        """What the first script call in a node's shell text does, or None
        when the text calls no script this reader can find."""
        found = self.calls(text, pack)
        return found[0] if found else None

    def calls(self, text: str, pack: Path) -> list[ScriptDoc]:
        """What each script call in a node's shell text does, in order, once
        per script and command, leaving out the calls this reader cannot
        find."""
        docs: list[ScriptDoc] = []
        seen: set[tuple[str, str | None]] = set()
        for found in _CALL.finditer(text):
            if (found.group(1), found.group(2)) in seen:
                continue
            seen.add((found.group(1), found.group(2)))
            doc = self._read_call(found, pack)
            if doc is not None:
                docs.append(doc)
        return docs

    def _read_call(self, found: re.Match[str], pack: Path) -> ScriptDoc | None:
        path = self._inside(pack / found.group(1))
        module = self._module(path) if path is not None else None
        if path is None or module is None:
            return None
        command = found.group(2)
        handler = module.commands.get(command) if command else None
        # A script with no command table runs what its top-level code calls.
        name = handler.target if handler else module.entry
        if module.commands and handler is None:
            name = None
        home, function = self._locate(path, name) if name else (path, None)
        starts = started_in(handler.code) if handler else set[str]()
        if function is not None:
            starts |= self._starts(home, function.name, _DEPTH, {})
        return ScriptDoc(
            file=home.relative_to(self._root).as_posix(),
            command=command,
            function=function.name if function else name,
            line=function.line + 1 if function else None,
            header=module.header,
            doc=_doc_of(module, command, handler, function),
            code=function.code if function else "",
            handler=handler.code if handler else "",
            starts=tuple(sorted(starts)),
        )

    def _inside(self, path: Path) -> Path | None:
        try:
            resolved = path.resolve()
        except OSError:
            return None
        inside = resolved.is_relative_to(self._root) and resolved.is_file()
        return resolved if inside else None

    def _module(self, path: Path) -> Module | None:
        try:
            stat = path.stat()
        except OSError:
            return None
        key = (stat.st_mtime_ns, stat.st_size)
        kept = self._modules.get(path)
        if kept is not None and kept[0] == key:
            return kept[1]
        module = None
        if stat.st_size <= _MAX_BYTES:
            try:
                module = read_module(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError):
                module = None
        self._modules[path] = (key, module)
        return module

    def _locate(self, path: Path, name: str) -> tuple[Path, Function | None]:
        """The module that declares a function, following its import when the
        script hands a command to a function from another module."""
        module = self._module(path)
        if module is None:
            return path, None
        if name in module.functions:
            return path, module.functions[name]
        imported = module.imports.get(name)
        if imported is None:
            return path, None
        spec, exported = imported
        other = self._inside(path.parent / spec)
        found = self._module(other) if other else None
        if other is None or found is None or exported not in found.functions:
            return path, None
        return other, found.functions[exported]

    def _starts(
        self, path: Path, name: str, depth: int, seen: dict[str, int]
    ) -> set[str]:
        """The workflows a function starts, itself or through the functions it
        calls in its own module and the modules it imports."""
        key = f"{path}#{name}"
        module = self._module(path)
        # A function reached before with as much depth left was searched as
        # far as this visit could go; one reached deeper is searched again.
        if seen.get(key, -1) >= depth or module is None:
            return set()
        seen[key] = depth
        function = module.functions.get(name)
        if function is None:
            return set()
        found = started_in(function.code)
        if depth == 0:
            return found
        for callee in set(_NAMES.findall(function.code)) - {name}:
            if callee in module.functions:
                found |= self._starts(path, callee, depth - 1, seen)
            elif callee in module.imports:
                spec, exported = module.imports[callee]
                other = self._inside(path.parent / spec)
                if other is not None:
                    found |= self._starts(other, exported, depth - 1, seen)
        return found


def _doc_of(
    module: Module,
    command: str | None,
    handler: Handler | None,
    function: Function | None,
) -> str:
    """What a command does: the comment above its function, else the comment
    above its table entry, else the header sentence that starts with its
    name."""
    if function is not None and function.doc:
        return function.doc
    if handler is not None and handler.doc:
        return handler.doc
    return module.command_doc(command) if command else ""
