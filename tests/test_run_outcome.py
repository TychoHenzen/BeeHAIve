"""What a finished run did, read from the shapes Archon's runs really return."""

from __future__ import annotations

from beehaiive.archon.failure import failure_cause
from beehaiive.archon.run_outcome import run_outcome
from beehaiive.records import Record

RATE_LIMITED = (
    "DAG workflow 'pbi-merge-queue' completed with failures: 'steps' "
    "(child_failed): Loop-group node 'steps' failed at iteration 2: "
    "'root__route': Bash node 'root__route' failed [exit 2]: closure snapshot "
    "failed: gh: API rate limit exceeded for user ID 5 (HTTP 403)"
)
MODEL_DOWN = (
    "DAG workflow 'pbi-build-queue' completed with failures: 'steps' "
    "(child_failed): Loop-group node 'steps' failed at iteration 3: "
    "'root__tasks': Loop-group node 'root__tasks' failed at iteration 1: "
    "'task__task-small': Node 'task__task-small' failed: provider reported "
    "transient: API Error: Can't reach the API server (ENOTFOUND)"
)
SCRIPT_BROKE = (
    "DAG workflow 'pbi-refine-queue' completed with failures: 'preflight' "
    "(exec_failed): Bash node 'preflight' failed [exit 2]: pbi.mjs: the "
    "Project has no Status field\nsecond line; 'close': Bash node 'close' "
    "failed [exit 1]: later"
)


def finished(
    value: Record | None,
    *,
    status: str = "completed",
    cost: float | None = None,
    error: str | None = None,
) -> Record:
    record: Record = {"status": status, "error": error}
    if value is not None:
        record["returns"] = {"availability": "available", "value": value}
    metadata: Record = {} if cost is None else {"total_cost_usd": cost}
    return {"status": status, "terminal_record": record, "metadata": metadata}


def test_a_queue_check_that_found_nothing_is_idle() -> None:
    value: Record = {
        "state": "idle",
        "reason": "idle: Todo roots ready for the build queue: 8 of 8 in Todo",
        "roots": [],
    }
    outcome = run_outcome(finished(value))
    assert outcome.kind == "idle"
    assert outcome.headline == "Todo roots ready for the build queue: 8 of 8 in Todo"


def test_a_merge_queue_check_with_only_an_idle_reason_is_idle() -> None:
    value: Record = {
        "discoveries": 0,
        "issue": None,
        "reason": "idle: no root waits for the merge queue",
        "steps": [],
    }
    outcome = run_outcome(finished(value))
    assert (outcome.kind, outcome.headline) == (
        "idle",
        "no root waits for the merge queue",
    )


def test_a_build_run_that_moved_an_issue_worked_and_keeps_its_steps() -> None:
    value: Record = {
        "issue": 545,
        "reason": "#545 moved to the merge queue",
        "steps": [
            {
                "issue": 545,
                "owner": "next-ticket",
                "outcome": "advanced",
                "summary": "x" * 3000,
            },
            "not a step",
        ],
    }
    outcome = run_outcome(finished(value, cost=1.06))
    assert (outcome.kind, outcome.headline, outcome.issue) == (
        "worked",
        "#545 moved to the merge queue",
        545,
    )
    assert outcome.cost == 1.06
    [step] = outcome.steps
    assert (step.owner, step.outcome, step.issue) == ("next-ticket", "advanced", 545)
    assert len(step.summary) == 2000 and step.summary.endswith("...")


def test_a_run_that_worked_and_then_stopped_is_held() -> None:
    reason = "#558 is held: issue #558 is parked: waiting for your answer"
    held = run_outcome(finished({"state": "picked", "issue": 558, "reason": reason}))
    assert (held.kind, held.held) == ("worked", True)
    parked = run_outcome(finished({"issue": 9, "parked": True, "reason": "x"}))
    assert parked.held
    moved = run_outcome(finished({"issue": 9, "reason": "#9 moved to the build queue"}))
    assert not moved.held


def test_the_first_failure_names_the_cause_not_a_later_one() -> None:
    error = (
        "'steps': Node 'task__small' failed: provider reported transient: "
        "Can't reach the API server; 'close': Bash node 'close' failed [exit 2]: "
        "error connecting to api.github.com"
    )
    cause = failure_cause(error)
    assert cause is not None
    assert cause.text == "The model API could not be reached"
    deep = failure_cause("Bash node 'x' failed [exit 1]: boom; 'y': rate limit")
    assert deep is not None
    assert (deep.text, deep.transient) == ("GitHub's API rate limit ran out", True)


def test_worktree_cleanup_worked_only_when_it_cleaned_something() -> None:
    def cleanup(cleaned: list[str]) -> Record:
        group: Record = {"cleaned": cleaned, "skipped": [{"branch": "b"}]}
        return {"worktrees": {"merged": group, "note": "not a group"}}

    assert run_outcome(finished(cleanup([]))).kind == "idle"
    one = run_outcome(finished(cleanup(["a"])))
    assert (one.kind, one.headline) == ("worked", "Cleaned up 1 worktree")
    two = run_outcome(finished(cleanup(["a", "b"])))
    assert two.headline == "Cleaned up 2 worktrees"


def test_a_return_with_true_flags_worked_and_an_empty_one_is_idle() -> None:
    answered: Record = {"approved": True, "answered": True, "problem": ""}
    outcome = run_outcome(finished(answered))
    assert (outcome.kind, outcome.headline) == ("worked", "approved, answered")
    listed = run_outcome(finished({"filed": [{"issue": 3}], "commented": []}))
    assert (listed.kind, listed.headline) == ("worked", "")
    empty = run_outcome(finished({"filed": [], "ok": False, "count": 0, "map": {}}))
    assert (empty.kind, empty.headline) == ("idle", "Returned nothing")


def test_a_run_that_returned_nothing_worked_only_if_it_paid_for_a_model() -> None:
    assert run_outcome(finished(None, cost=0.5)).kind == "worked"
    assert run_outcome(finished(None)).kind == "unclear"
    assert run_outcome(finished(None, cost=0)).kind == "unclear"


def test_a_failed_run_names_its_cause_and_whether_it_was_the_network() -> None:
    outcome = run_outcome(finished(None, status="failed", error=RATE_LIMITED))
    assert outcome.kind == "failed"
    assert outcome.headline == "GitHub's API rate limit ran out"
    assert (outcome.cause_node, outcome.transient) == ("root__route", True)


def test_a_cancelled_run_keeps_the_failure_that_came_before() -> None:
    outcome = run_outcome(finished(None, status="cancelled", error=MODEL_DOWN))
    assert outcome.kind == "cancelled"
    assert outcome.headline == "The model API could not be reached"
    assert outcome.cause_node == "task__task-small"


def test_a_failure_with_no_error_text_has_no_headline() -> None:
    outcome = run_outcome(finished(None, status="failed"))
    assert (outcome.kind, outcome.headline, outcome.cause_node) == ("failed", "", None)


def test_a_running_run_is_active_and_an_odd_shape_is_unclear() -> None:
    assert run_outcome({"status": "running"}).kind == "active"
    odd: Record = {"status": "completed", "terminal_record": "?", "metadata": []}
    assert run_outcome(odd).kind == "unclear"


def test_a_real_failure_reads_as_the_innermost_node_and_its_first_line() -> None:
    cause = failure_cause(SCRIPT_BROKE)
    assert cause is not None
    assert (cause.node, cause.transient) == ("preflight", False)
    assert cause.text == "pbi.mjs: the Project has no Status field"


def test_a_failure_cause_falls_back_to_the_error_and_the_named_node() -> None:
    cause = failure_cause("x" * 300, "pick")
    assert cause is not None
    assert cause.node == "pick"
    assert len(cause.text) == 160 and cause.text.endswith("...")
    assert failure_cause("  ") is None
    assert failure_cause(None) is None


def test_github_being_unreachable_is_transient() -> None:
    cause = failure_cause("gh repo view: error connecting to api.github.com")
    assert cause is not None
    assert (cause.text, cause.transient) == ("GitHub could not be reached", True)


def test_an_outcome_reads_as_json() -> None:
    value: Record = {"reason": "done", "steps": [{"owner": "fix", "blocked": "ci"}]}
    assert run_outcome(finished(value)).to_json() == {
        "kind": "worked",
        "headline": "done",
        "issue": None,
        "causeNode": None,
        "transient": False,
        "cost": None,
        "held": False,
        "steps": [
            {
                "owner": "fix",
                "outcome": "",
                "summary": "",
                "issue": None,
                "blocked": "ci",
            }
        ],
    }
