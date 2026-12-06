"""What one script module declares, read from its text: its functions, its
imports, how its command table hands each command on (commandtable.py), and
what its top-level code runs.

The dod-guard packs write their scripts one way: declarations and the braces
that close them at column 0, one runCli command table, and comments above
what they explain. This reader leans on that layout rather than parsing
JavaScript, so a script written another way shows less instead of failing.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass

from .commandtable import Handler, calls_runcli, read_commands
from .jstext import CALLS, comment_text, join_words

_DECL = re.compile(
    r"^(?:export\s+)?(?:default\s+)?(?:async\s+)?"
    r"(?:function\s*\*?\s*([A-Za-z_$][\w$]*)|(?:const|let|var)\s+([A-Za-z_$][\w$]*)\s*=)"
)
_IMPORT = re.compile(r"""import\s*\{([^}]*)\}\s*from\s*["'](\.[^"']+)["']""", re.S)
_SENTENCE_END = re.compile(r"(?<=[.!?])\s+")
# Top-level lines that bring names in or hand them out and run nothing.
_NOT_RUN = ("import ", "export {", "export *", "}")
_MAX_CODE_LINES = 160


@dataclass(frozen=True)
class Function:
    name: str
    line: int
    doc: str
    code: str


@dataclass(frozen=True)
class Module:
    header: str
    functions: dict[str, Function]
    # A local name to the relative module it was imported from and the name
    # that module exports it under (`{ launch as go }` maps go to launch).
    imports: dict[str, tuple[str, str]]
    commands: dict[str, Handler]
    # What the script's top-level code runs when it has no command table.
    entry: str | None

    def command_doc(self, command: str) -> str:
        """The sentence of the header that starts with a command's name and a
        word, as in "collect reads what Archon ran in the last day ...", or "".
        A usage line such as "prep --dir=<artifacts> ..." is no sentence."""
        for sentence in _SENTENCE_END.split(self.header.replace("\n\n", " ")):
            words = sentence.split()
            if len(words) > 1 and words[0] == command and words[1].isalpha():
                return sentence
        return ""


def read_module(text: str) -> Module:
    lines = text.splitlines()
    functions: dict[str, Function] = {}
    for at, line in enumerate(lines):
        found = _DECL.match(line)
        if found is None:
            continue
        name = found.group(1) or found.group(2)
        functions.setdefault(
            name, Function(name, at, _doc(lines, at), _code(lines, at))
        )
    imports = _imports(text)

    def known(name: str) -> bool:
        return name in functions or name in imports

    return Module(
        header=_header(lines),
        functions=functions,
        imports=imports,
        commands=read_commands(text, known),
        # A script that hands its commands to runCli runs nothing else.
        entry=None if calls_runcli(text) else _entry(lines, functions, known),
    )


def _doc(lines: list[str], at: int) -> str:
    words: list[str] = []
    above = at - 1
    while above >= 0:
        text = comment_text(lines[above])
        if text is None:
            break
        words.insert(0, text)
        above -= 1
    return join_words(words)


def _header(lines: list[str]) -> str:
    words: list[str] = []
    for line in lines:
        if line.startswith("#!"):
            continue
        text = comment_text(line)
        if text is None:
            break
        words.append(text)
    return join_words(words)


def _code(lines: list[str], at: int) -> str:
    """A declaration's lines, through the brace that closes it at column 0, or
    up to the next line at column 0 for a one-line declaration."""
    end = at
    for after in range(at + 1, min(len(lines), at + _MAX_CODE_LINES)):
        line = lines[after]
        if line[:1] in ("}", ")", "]"):
            end = after
            break
        if not line.strip():
            continue
        if line[0].isspace():
            end = after
        elif comment_text(line) is None:
            break
        # A comment at column 0 belongs to the declaration below it.
    return "\n".join(lines[at : end + 1])


def _imports(text: str) -> dict[str, tuple[str, str]]:
    found: dict[str, tuple[str, str]] = {}
    for names, spec in _IMPORT.findall(text):
        for part in names.split(","):
            words = part.split()
            if words:
                found[words[-1]] = (spec, words[0])
    return found


def _entry(
    lines: list[str], functions: dict[str, Function], known: Callable[[str], bool]
) -> str | None:
    """The first function of this module, or one it imports, that the
    script's top-level code calls, such as `main()` or the body of an
    `if (isEntry(import.meta.url)) {...}` block."""
    declared = {function.line for function in functions.values()}
    code: list[str] = []
    top = False
    for at, line in enumerate(lines):
        if not line.strip() or comment_text(line) is not None:
            continue
        if line[0].isspace():
            # A line inside a top-level statement, not inside a declaration.
            if top:
                code.append(line)
            continue
        top = at not in declared and not line.startswith(_NOT_RUN)
        # An `if` line only asks whether the script was started.
        if top and not line.startswith("if "):
            code.append(line)
    calls = CALLS.findall("\n".join(code))
    return next((name for name in calls if known(name)), None)
