"""The records every Config tab answers with: entries, groups and listings.

Every tab answers with the same shape: groups of entries, where an entry names
a (source, path) the editor can open. Listing reads names and front matter
only; the editor fetches a file's text when it is picked.
"""

from __future__ import annotations

from collections.abc import Iterable, Sequence
from typing import TypedDict, Unpack

from ..records import Record
from .frontmatter import frontmatter, head
from .sources import ConfigFileError, Source, Target


def entry(
    target: Target,
    title: str | None = None,
    description: str | None = None,
    badges: Iterable[str] = (),
    children: Sequence[Record] = (),
    **extra: object,
) -> Record:
    return {
        "source": target.source,
        "path": target.path,
        "title": title or target.path,
        "description": description,
        "kind": target.kind,
        "editable": target.editable,
        "deletable": target.deletable,
        "exists": target.absolute.is_file(),
        "badges": [b for b in badges if b],
        "children": list(children),
        **extra,
    }


def static(
    title: str, description: str | None, kind: str, badges: Iterable[str] = ()
) -> Record:
    """An entry the editor cannot open, because there is no file it may show."""
    return {
        "source": None,
        "path": None,
        "title": title,
        "description": description,
        "kind": kind,
        "editable": False,
        "deletable": False,
        "exists": True,
        "badges": [b for b in badges if b],
        "children": [],
    }


def pinned(source: Source, path: str, description: str | None = None) -> Record:
    """An entry for a file a tab always lists, even one the rules refuse.

    Such a file may be a link to a place outside its folder, such as a CLAUDE.md
    kept in a dotfiles repository. The entry then says why it does not open,
    instead of the whole tab failing.
    """
    try:
        target = source.target(path)
    except ConfigFileError as error:
        return static(path, error.message, "refused", ["not opened here"])
    return entry(target, path, description)


def described(target: Target, title: str | None = None) -> Record:
    """An entry titled and described from the file's front matter."""
    fields = frontmatter(head(target.absolute))
    return entry(
        target,
        title or fields.get("name") or target.absolute.stem,
        fields.get("description"),
    )


class GroupOptions(TypedDict, total=False):
    """How a group shows: a detail line, a warning, a New button, open at first."""

    detail: str | None
    warning: str | None
    create: Record | None
    open_: bool


def group(
    ident: str, title: str, entries: Sequence[Record], **options: Unpack[GroupOptions]
) -> Record:
    return {
        "id": ident,
        "title": title,
        "detail": options.get("detail"),
        "warning": options.get("warning"),
        "entries": list(entries),
        "create": options.get("create"),
        "open": options.get("open_", False),
    }


def create(source: Source, folder: str, kind: str, label: str) -> Record:
    return {"source": source.id, "dir": folder, "kind": kind, "label": label}


def found(source: Source, paths: Iterable[str]) -> list[Target]:
    """The targets among paths that exist, in order."""
    return [
        t for p in paths if (t := source.find(p)) is not None and t.absolute.is_file()
    ]


def listing(tab: str, groups: Sequence[Record], notes: Sequence[str] = ()) -> Record:
    return {
        "tab": tab,
        "groups": [g for g in groups if g["entries"] or g["create"]],
        "notes": list(notes),
    }
