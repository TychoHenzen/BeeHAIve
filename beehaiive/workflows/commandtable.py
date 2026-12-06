"""How a script's runCli table hands each command on.

A dod-guard script that takes commands gives runCli one `commands` table,
written out after `commands:` or kept in a named object, with every entry at
one indent. An entry names a function, wraps a call to one, or writes out a
body of its own, and the comment above an entry says what the command does.
"""

from __future__ import annotations

import re
import textwrap
from collections.abc import Callable
from dataclasses import dataclass

from .jstext import CALLS, comment_text, indent, join_words

_NAME = re.compile(r"^[A-Za-z_$][\w$]*$")
_WORDS = re.compile(r"[A-Za-z_$][\w$]*")
_SHELL = re.compile(r"\brunCli\s*\(")
_TABLE = re.compile(r"\bcommands\s*:\s*")
# `runCli({ url, commands })`: the table is the object named `commands`.
_SHORTHAND_TABLE = re.compile(r"(?<![\w$.])commands\s*(?:,|$)", re.M)
# The first line of a table entry: `name,`, `name(args) {` or `name: value`.
_SHORTHAND = re.compile(r"^\s*([A-Za-z_$][\w$]*)\s*,?\s*$")
_METHOD = re.compile(r"^\s*(?:async\s+)?([A-Za-z_$][\w$]*)\s*\(")
_PROPERTY = re.compile(r"""^\s*["']?([\w-]+)["']?\s*:\s*(.*)$""")


@dataclass(frozen=True)
class Handler:
    """How the command table hands one command on. `target` is the first
    function of the script, or one it imports, that the handler calls. `code`
    is the handler's own text when the table writes out a body of its own, and
    "" when it names a function or wraps one call. `doc` is the comment above
    the entry."""

    target: str | None
    doc: str
    code: str


def calls_runcli(text: str) -> bool:
    return _SHELL.search(text) is not None


def read_commands(text: str, known: Callable[[str], bool]) -> dict[str, Handler]:
    """Each command of the table and how its entry hands it on. `known` says
    whether the script declares or imports a name. An entry starts at the
    table's own indent and runs until the next one, so a handler written over
    several lines stays whole, and comments at that indent belong to the entry
    below them."""
    body = _table(text)
    if body is None:
        return {}
    lines = [line for line in body.splitlines() if line.strip()]
    own = [indent(line) for line in lines if comment_text(line) is None]
    if not own:
        return {}
    entries: list[tuple[list[str], list[str]]] = []
    comments: list[str] = []
    for line in lines:
        opens = indent(line) <= own[0]
        words = comment_text(line)
        if opens and words is not None:
            comments.append(words)
        elif opens and line.strip()[0] not in "})]":
            entries.append((comments, [line]))
            comments = []
        elif entries:
            entries[-1][1].append(line)
    table: dict[str, Handler] = {}
    for words, entry in entries:
        found = _handler(entry, join_words(words), known)
        if found is not None:
            table[found[0]] = found[1]
    return table


def _braced(text: str, at: int) -> str:
    """The text between the brace at `at` and the brace that closes it."""
    depth = 0
    for end in range(at, len(text)):
        depth += {"{": 1, "}": -1}.get(text[end], 0)
        if depth == 0:
            return text[at + 1 : end]
    return text[at + 1 :]


def _value(text: str, at: int) -> str:
    """A property's value: the text from `at` to the comma or closing bracket
    that ends it, however many lines it spans."""
    depth = 0
    for end in range(at, len(text)):
        char = text[end]
        if char in "([{":
            depth += 1
        elif depth == 0 and char in ",)]}":
            return text[at:end]
        elif char in ")]}":
            depth -= 1
    return text[at:]


def _table(text: str) -> str | None:
    """The inside of the command table that runCli's own argument gives:
    written out after `commands:`, a named object the value reads, as in
    `commands: Object.fromEntries(Object.entries(COMMANDS).map(...))`, or the
    object a shorthand `commands` property names. A `commands:` key anywhere
    else in the script is no table."""
    shell = _SHELL.search(text)
    if shell is None:
        return None
    opening = text.find("{", shell.end())
    # runCli's argument is an object literal; one held in a variable is not
    # read.
    if opening == -1 or text[shell.end() : opening].strip():
        return None
    argument = _braced(text, opening)
    opened = _TABLE.search(argument)
    if opened is not None:
        at = opened.end()
        if argument.startswith("{", at):
            return _braced(argument, at)
        names = _WORDS.findall(_value(argument, at))
    elif _SHORTHAND_TABLE.search(argument):
        names = ["commands"]
    else:
        return None
    for name in names:
        named = re.search(
            rf"^(?:export\s+)?(?:const|let|var)\s+{re.escape(name)}\s*=\s*\{{",
            text,
            re.M,
        )
        if named is not None:
            return _braced(text, named.end() - 1)
    return None


def _handler(
    entry: list[str], doc: str, known: Callable[[str], bool]
) -> tuple[str, Handler] | None:
    """One entry's command and handler, or None for a line that is no entry."""
    first = entry[0]
    shorthand = _SHORTHAND.match(first)
    if shorthand is not None:
        return shorthand.group(1), Handler(shorthand.group(1), doc, "")
    whole = textwrap.dedent("\n".join(entry)).strip()
    prop = _PROPERTY.match(first)
    method = _METHOD.match(first)
    if prop is not None:
        key = prop.group(1)
        value = "\n".join([prop.group(2), *entry[1:]]).strip().rstrip(",").strip()
        if _NAME.match(value):
            return key, Handler(value, doc, "")
        body = value.split("=>", 1)[-1].lstrip()
        block = body.startswith("{") or value.startswith(("function", "async func"))
    elif method is not None:
        key = method.group(1)
        body = "\n".join(entry)[method.end() :]
        block = True
    else:
        return None
    target = next((name for name in CALLS.findall(body) if known(name)), None)
    return key, Handler(target, doc, whole if block else "")
