"""Find the node a failed Archon run went wrong in, from its events.

Archon records a node_failed event each time a node fails, with that node's
own error, its exit code, its failure kind and whether its output was cut.
The first node that failed on its own account is where the run went wrong,
and its last attempt says why. A loop group that failed only because a node
inside it did ("child_failed") adds nothing.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TypeGuard

from ..records import Record, as_dict, dig, get_int, get_str


def failed_node(events: Iterable[object]) -> Record | None:
    """The data of the last attempt of the first node that failed on its own
    account, or None when no node failed."""
    failed = sorted(filter(_own_failure, map(as_dict, events)), key=_order)
    if not failed:
        return None
    step = failed[0].get("step_name")
    last = next(event for event in reversed(failed) if event.get("step_name") == step)
    return as_dict(last.get("data")) or {}


def _own_failure(event: Record | None) -> TypeGuard[Record]:
    """Whether `event` says a node failed, other than a loop group that failed
    only because a node inside it did."""
    return (
        get_str(event, "event_type") == "node_failed"
        and dig(event, "data", "failure_kind") != "child_failed"
    )


def _order(event: Record) -> int:
    return get_int(event, "event_order")
