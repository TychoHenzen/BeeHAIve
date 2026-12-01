"""Withdraw one queued start from Archon's queue."""

from __future__ import annotations

from ...records import as_dict, get_str
from ..cli import ARCHON_ID, ArchonCli, ArchonCliError
from .fire import Fire


def _request_status(cli: ArchonCli, request_id: str) -> str | None:
    try:
        return get_str(as_dict(cli.json(["trigger", "inspect", request_id])), "status")
    except ArchonCliError:
        return None


def withdraw(cli: ArchonCli, fire: Fire) -> tuple[str, str]:
    """Withdraw one queued start: ("withdrawn", ""), ("moved", its status now)
    when it left the queue first, or ("failed", why)."""
    if not ARCHON_ID.fullmatch(fire.request_id):
        return "failed", "Archon did not give this queued start a request id."
    try:
        cli.json(["trigger", "withdraw", fire.request_id])
    except ArchonCliError as error:
        # Another binding's fire drains the host and may admit it first;
        # Archon then refuses, since only untouched queued work can go.
        status = _request_status(cli, fire.request_id)
        if status is not None and status != "queued":
            return "moved", status
        return "failed", error.message
    return "withdrawn", ""
