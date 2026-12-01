"""One fire of a trigger binding, as `trigger inspect` describes its receipt."""

from __future__ import annotations

from dataclasses import dataclass

from ...records import Record, as_dict, as_list, dig, get_str
from ..cli import ARCHON_ID, ArchonCli, ArchonCliError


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


def text(record: Record | None, key: str) -> str:
    """A field Archon left out, or gave another type, reads as empty."""
    return get_str(record, key) or ""


def _binding_entry(loaded: object, binding_id: str) -> Record | None:
    """The part of an inspected receipt that is about this binding."""
    for entry in map(as_dict, as_list(dig(loaded, "bindings"))):
        if get_str(entry, "bindingId") == binding_id:
            return entry
    return None


def _request_id(entry: Record | None, request: str) -> str:
    # Archon gives the request id only while the request is not withdrawn, and
    # a queued one must say so twice before it is withdrawn.
    disposition = as_dict(dig(entry, "disposition"))
    if get_str(disposition, "status") != request:
        return ""
    return text(disposition, "requestId")


def read_fire(cli: ArchonCli, row: Record, binding_id: str) -> Fire | None:
    """What `row`'s receipt says about this binding, or None when it cannot be
    read."""
    receipt_id = text(row, "id")
    if not ARCHON_ID.fullmatch(receipt_id):
        return None
    try:
        loaded = cli.json(["trigger", "inspect", receipt_id])
    except ArchonCliError:
        return None
    entry = _binding_entry(loaded, binding_id)
    request = text(entry, "requestStatus")
    return Fire(
        receipt_id=receipt_id,
        received_at=text(row, "receivedAt"),
        resource=text(as_dict(dig(entry, "intent")), "resource"),
        request=request,
        request_id=_request_id(entry, request),
    )
