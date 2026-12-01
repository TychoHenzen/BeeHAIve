"""Find the starts a trigger binding queued that Archon still holds.

Archon has no command that lists queued requests, so they are found through
the binding's receipts: `trigger list` names each fire's binding, and `trigger
inspect` says what became of the start it asked for.
"""

from __future__ import annotations

from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field

from ..records import Record, as_dict, as_list, dig, get_str
from .cli import ARCHON_ID, ArchonCli, ArchonCliError
from .receipts import INSPECT_WORKERS, LIST_LIMIT

# ASSUMPTION: sixty receipts (about fifteen seconds at four at a time) is the
# longest a click should wait. A binding reaches a started run well before
# that unless every fire for half a day was refused or skipped.
MAX_INSPECTS = 60


@dataclass(frozen=True)
class Fire:
    """What one receipt says about the start this binding asked for."""

    receipt_id: str
    received_at: str
    resource: str
    # admitted, queued, skipped or withdrawn; "" when the fire asked for no
    # start, as when Archon refused it.
    request: str
    request_id: str

    @property
    def queued(self) -> bool:
        return self.request == "queued"


@dataclass
class Search:
    queued: list[Fire] = field(default_factory=list[Fire])
    unread: int = 0
    # Whether every fire that could still hold a queued start was read.
    complete: bool = True
    inspected: int = 0


def receipt_rows(cli: ArchonCli) -> list[Record]:
    """Archon's newest receipts, as `trigger list` prints them."""
    loaded = cli.json(["trigger", "list", "--limit", str(LIST_LIMIT)])
    rows = [row for row in map(as_dict, as_list(loaded)) if row is not None]
    if not rows and loaded != []:
        raise ArchonCliError("archon trigger list did not print a list of receipts.")
    return rows


def _fire(cli: ArchonCli, row: Record, binding_id: str) -> Fire | None:
    """What `row`'s receipt says about this binding, or None when it cannot be read."""
    receipt_id = get_str(row, "id")
    if receipt_id is None or not ARCHON_ID.fullmatch(receipt_id):
        return None
    try:
        loaded = as_dict(cli.json(["trigger", "inspect", receipt_id]))
    except ArchonCliError:
        return None
    entries = [as_dict(entry) for entry in as_list(dig(loaded, "bindings"))]
    entry = next(
        (e for e in entries if e is not None and get_str(e, "bindingId") == binding_id),
        None,
    )
    disposition = as_dict(dig(entry, "disposition"))
    request = get_str(entry, "requestStatus") or ""
    # Archon gives the request id only while the request is not withdrawn, and
    # a queued one must say so twice before it is withdrawn.
    request_id = get_str(disposition, "requestId") or ""
    if get_str(disposition, "status") != request:
        request_id = ""
    return Fire(
        receipt_id=receipt_id,
        received_at=get_str(row, "receivedAt") or "",
        resource=get_str(as_dict(dig(entry, "intent")), "resource") or "",
        request=request,
        request_id=request_id,
    )


def find_queued(
    cli: ArchonCli, rows: Sequence[Record], source_id: str, binding_id: str
) -> Search:
    """The starts this binding asked for that Archon still holds in its queue,
    found from `rows`, the receipts `receipt_rows` listed.

    Archon admits a resource's queued requests in the order they came, and a
    new request is admitted at once only when nothing is queued ahead of it.
    So a start this binding got admitted proves that none of its older starts
    on that resource is still queued, and the walk back through its fires
    stops there. A skipped fire proves nothing: once a binding goes from queue
    back to skip, its newer fires are skipped behind the older queued ones.

    ASSUMPTION: the binding kept the same resource and launch (folder and
    isolation) while it had starts queued. The walk stops once every resource
    it has seen has a started run, so starts queued on a resource the binding
    has since left are not reached. And Archon passes over a queued start
    whose checkout is busy, so a start with another launch could be admitted
    ahead of it.
    """
    mine = [row for row in rows if get_str(row, "sourceInstanceId") == source_id]
    mine.sort(key=lambda row: get_str(row, "receivedAt") or "", reverse=True)
    search = Search()
    used: set[str] = set()
    proven: set[str] = set()
    stopped = False

    def read(row: Record) -> Fire | None:
        return _fire(cli, row, binding_id)

    with ThreadPoolExecutor(INSPECT_WORKERS) as pool:
        for start in range(0, min(len(mine), MAX_INSPECTS), INSPECT_WORKERS):
            chunk = mine[start : min(start + INSPECT_WORKERS, MAX_INSPECTS)]
            search.inspected += len(chunk)
            for fire in pool.map(read, chunk):
                if fire is None:
                    search.unread += 1
                    continue
                if not fire.request:
                    continue
                used.add(fire.resource)
                if fire.request == "admitted":
                    proven.add(fire.resource)
                if fire.queued:
                    search.queued.append(fire)
            if used and used <= proven:
                stopped = True
                break
    # Without a started run to stop at, every fire must have been read, and
    # the listing must hold all of Archon's receipts, not just the newest.
    walked_all = search.inspected == len(mine) and len(rows) < LIST_LIMIT
    search.complete = stopped or walked_all
    return search
