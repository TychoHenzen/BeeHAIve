"""Say what an Archon run did: real work, script-only work, an idle check, or
a failure. Real work called a model, which the run's cost shows.

Most runs on this machine are queue checks that fire every few minutes and
find nothing to do, and Archon calls those "completed" just like a run that
moved an issue to the merge queue. The difference lives in the value the
workflow's last node returns, which Archon keeps in the run's terminal record.

That value has no shape shared by every workflow, so the rules below run in
order and fall back to "unclear" rather than guess. Every field is read
through the records helpers, so an unexpected shape reads as unclear, never
as an exception.
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from typing import Literal

from ..records import Record, as_dict, as_list, dig, get_str
from .failure import failure_cause

Kind = Literal["worked", "scripted", "idle", "failed", "cancelled", "active", "unclear"]
TERMINAL = frozenset({"completed", "failed", "cancelled"})
# Archon can still change a failed run: abandoning it cancels it, and resuming
# it runs it again under the same id. A completed or cancelled run stays so.
FINAL = frozenset({"completed", "cancelled"})
# ASSUMPTION: the pbi queues return state "idle" when they found nothing, and
# the build and merge queues, which return no state, start their reason with
# "idle:". Both come from archon-home's workflows, not from Archon itself.
# A queue that finds an earlier run of itself still going does nothing either,
# and says so with state "busy" or a reason that starts with "busy:", so those
# count as idle too (their reason, "<queue> is already running (<run>)", stays
# as the headline). Without this, that reason would read as work done.
_IDLE_STATES = frozenset({"idle", "busy"})
_IDLE_PREFIX = re.compile(r"^\s*(?:idle|busy)\s*:\s*", re.I)
# ASSUMPTION: a pbi queue that worked on an issue and then had to stop says
# "#N is held: <why>", or returns parked true. It did work, and now waits.
_HELD = re.compile(r"#\d+ is held\b", re.I)
_SUMMARY_LIMIT = 2000


@dataclass(frozen=True)
class Step:
    """One stage a pbi queue run carried an issue through."""

    owner: str
    outcome: str
    summary: str
    issue: int | None
    blocked: str

    def to_json(self) -> Record:
        return {
            "owner": self.owner,
            "outcome": self.outcome,
            "summary": self.summary,
            "issue": self.issue,
            "blocked": self.blocked,
        }


@dataclass(frozen=True)
class RunOutcome:
    kind: Kind
    headline: str
    issue: int | None = None
    cause_node: str | None = None
    cause_detail: str = ""
    transient: bool = False
    cost: float | None = None
    held: bool = False
    steps: tuple[Step, ...] = field(default=())

    def to_json(self) -> Record:
        return {
            "kind": self.kind,
            "headline": self.headline,
            "issue": self.issue,
            "causeNode": self.cause_node,
            "causeDetail": self.cause_detail,
            "transient": self.transient,
            "cost": self.cost,
            "held": self.held,
            "steps": [step.to_json() for step in self.steps],
        }


def run_outcome(run: Record, events: Iterable[object] = ()) -> RunOutcome:
    """Classify one run from Archon's run detail: the `run` object and its
    `events`, which say which node failed and why."""
    status = get_str(run, "status") or ""
    record = as_dict(run.get("terminal_record")) or {}
    value = as_dict(dig(record, "returns", "value"))
    cost = _cost(run)
    if status not in TERMINAL:
        return RunOutcome("active", "", cost=cost)
    # Archon marks some runs "completed" with an outcome of "failed"; those
    # failed, whatever their last node returned.
    if status != "completed" or get_str(run, "outcome") == "failed":
        cause = failure_cause(run, events)
        kind: Kind = "cancelled" if status == "cancelled" else "failed"
        if cause is None:
            return RunOutcome(kind, "", cost=cost)
        return RunOutcome(
            kind,
            cause.text,
            cause_node=cause.node,
            cause_detail=cause.detail,
            transient=cause.transient,
            cost=cost,
        )
    outcome = _completed(value, cost)
    # A run that did something without paying for a model only ran scripts:
    # a queue that started a worker, a dispatch that fired a stage, a cleanup.
    # ASSUMPTION: Archon records metadata.total_cost_usd on every run whose
    # agent nodes called a model. On 2026-12-17 that held for all 435 runs
    # completed in the day before: each run with an agent node had a cost,
    # and no run without one did.
    if outcome.kind == "worked" and cost is None:
        return replace(outcome, kind="scripted")
    return outcome


def _completed(value: Record | None, cost: float | None) -> RunOutcome:
    if value is None:
        # Nothing returned. A run that paid for a model did something with it.
        return RunOutcome("worked" if cost else "unclear", "", cost=cost)
    reason = get_str(value, "reason") or ""
    issue = _issue(value.get("issue"))
    steps = tuple(_steps(value.get("steps")))
    if get_str(value, "state") in _IDLE_STATES or _IDLE_PREFIX.match(reason):
        return RunOutcome("idle", _IDLE_PREFIX.sub("", reason, count=1), cost=cost)
    cleaned = _cleaned_worktrees(value)
    if cleaned is not None:
        if cleaned == 0:
            return RunOutcome("idle", "No worktree was ready to clean up", cost=cost)
        noun = "worktree" if cleaned == 1 else "worktrees"
        return RunOutcome("worked", f"Cleaned up {cleaned} {noun}", cost=cost)
    if reason or steps or issue is not None or cost:
        held = value.get("parked") is True or bool(_HELD.search(reason))
        return RunOutcome(
            "worked", reason, issue=issue, cost=cost, held=held, steps=steps
        )
    flags = [key for key, flag in value.items() if flag is True]
    if flags or any(_filled(item) for item in value.values()):
        return RunOutcome("worked", ", ".join(flags), cost=cost)
    # Every field it returned is empty, false or zero: it found nothing to do.
    return RunOutcome("idle", "Returned nothing", cost=cost)


def _filled(value: object) -> bool:
    record = as_dict(value)
    if record is not None:
        return len(record) > 0
    if as_list(value):
        return True
    return isinstance(value, str | int | float) and bool(value)


def _cleaned_worktrees(value: Record) -> int | None:
    """How many worktrees a worktree-cleanup run removed, or None for a run
    that returned something else."""
    worktrees = as_dict(value.get("worktrees"))
    if worktrees is None:
        return None
    return sum(
        len(as_list(dig(group, "cleaned")))
        for group in worktrees.values()
        if as_dict(group) is not None
    )


def _steps(raw: object) -> list[Step]:
    steps: list[Step] = []
    for item in as_list(raw):
        step = as_dict(item)
        if step is None:
            continue
        summary = get_str(step, "summary") or ""
        if len(summary) > _SUMMARY_LIMIT:
            summary = summary[: _SUMMARY_LIMIT - 3].rstrip() + "..."
        steps.append(
            Step(
                owner=get_str(step, "owner") or "",
                outcome=get_str(step, "outcome") or "",
                summary=summary,
                issue=_issue(step.get("issue")),
                blocked=get_str(step, "blocked") or "",
            )
        )
    return steps


def _issue(value: object) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value > 0:
        return value
    return None


def _cost(run: Record) -> float | None:
    value = dig(run, "metadata", "total_cost_usd")
    if isinstance(value, (int, float)) and not isinstance(value, bool) and value > 0:
        return float(value)
    return None
