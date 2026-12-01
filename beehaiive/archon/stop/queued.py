"""Find the starts a trigger binding queued that Archon still holds.

Archon has no command that lists queued requests, so they are found through
the binding's receipts: `trigger list` names each fire's binding, and `trigger
inspect` says what became of the start it asked for.
"""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from concurrent.futures import ThreadPoolExecutor
from functools import partial

from ...records import Record, as_dict, as_list, get_str
from ..cli import ArchonCli, ArchonCliError
from ..receipts import INSPECT_WORKERS, LIST_LIMIT
from .fire import read_fire, text
from .search import Search
from .target import Target

# ASSUMPTION: sixty receipts (about fifteen seconds at four at a time) is the
# longest a click should wait. A binding reaches a started run well before
# that unless every fire for half a day was refused or skipped.
MAX_INSPECTS = 60


def receipt_rows(cli: ArchonCli) -> list[Record]:
    """Archon's newest receipts, as `trigger list` prints them."""
    loaded = cli.json(["trigger", "list", "--limit", str(LIST_LIMIT)])
    rows = [row for row in map(as_dict, as_list(loaded)) if row is not None]
    if not rows and loaded != []:
        raise ArchonCliError("archon trigger list did not print a list of receipts.")
    return rows


def _newest_first(rows: Sequence[Record], source_id: str) -> list[Record]:
    mine = [row for row in rows if get_str(row, "sourceInstanceId") == source_id]
    return sorted(mine, key=lambda row: text(row, "receivedAt"), reverse=True)


def _chunks(rows: list[Record]) -> Iterator[list[Record]]:
    """The first MAX_INSPECTS rows, as many at a time as are inspected at once."""
    rows = rows[:MAX_INSPECTS]
    for start in range(0, len(rows), INSPECT_WORKERS):
        yield rows[start : start + INSPECT_WORKERS]


def find_queued(cli: ArchonCli, rows: Sequence[Record], target: Target) -> Search:
    """The starts `target` asked for that Archon still holds in its queue,
    found from `rows`, the receipts `receipt_rows` listed.

    Archon admits a resource's queued requests in the order they came, so a
    start this binding got admitted proves none of its older starts on that
    resource is still queued, and the walk back through its fires stops there.
    A skipped fire proves nothing: once a binding goes from queue back to skip,
    its newer fires are skipped behind the older queued ones.
    """
    mine = _newest_first(rows, target.source_id)
    search = Search()
    read = partial(read_fire, cli, binding_id=target.binding_id)
    with ThreadPoolExecutor(INSPECT_WORKERS) as pool:
        for chunk in _chunks(mine):
            search.inspected += len(chunk)
            for fire in pool.map(read, chunk):
                search.take(fire)
            # ASSUMPTION: the binding kept its resource and launch (folder and
            # isolation) while it had starts queued. Starts on a resource it
            # left are not reached, and Archon passes over a queued start
            # whose checkout is busy, so one with another launch can go first.
            if search.proven_all:
                return search
    # Without a started run to stop at, every fire must have been read, and
    # the listing must hold all of Archon's receipts, not just the newest.
    search.complete = search.inspected == len(mine) and len(rows) < LIST_LIMIT
    return search
