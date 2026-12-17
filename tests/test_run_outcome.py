"""What a finished run did, read from the shapes Archon's runs really return."""

from __future__ import annotations

from beehaiive.archon.run_outcome import run_outcome
from beehaiive.records import Record

# Archon's own error for a run whose loop failed: every failure nested into
# one sentence. The outcome reads the node's event instead.
NESTED = (
    "DAG workflow 'pbi-merge-queue' completed with failures: 'steps' "
    "(child_failed): Loop-group node 'steps' failed at iteration 2: "
    "'root__route': Bash node 'root__route' failed [exit 2]: {"
)


def node_failed(node: str, error: str) -> Record:
    return {
        "event_type": "node_failed",
        "event_order": 7,
        "step_name": f"steps.{node}",
        "data": {"node": {"id": node}, "error": error, "failure_kind": "exec_failed"},
    }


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
    value: Record = {"state": "picked", "issue": 558, "reason": reason}
    held = run_outcome(finished(value, cost=0.8))
    assert (held.kind, held.held) == ("worked", True)
    # A run that parked an issue without calling a model is held too.
    parked = run_outcome(finished({"issue": 9, "parked": True, "reason": "x"}))
    assert (parked.kind, parked.held) == ("scripted", True)
    moved = run_outcome(finished({"issue": 9, "reason": "#9 moved to the build queue"}))
    assert not moved.held


def test_worktree_cleanup_ran_scripts_only_when_it_cleaned_something() -> None:
    def cleanup(cleaned: list[str]) -> Record:
        group: Record = {"cleaned": cleaned, "skipped": [{"branch": "b"}]}
        return {"worktrees": {"merged": group, "note": "not a group"}}

    assert run_outcome(finished(cleanup([]))).kind == "idle"
    one = run_outcome(finished(cleanup(["a"])))
    assert (one.kind, one.headline) == ("scripted", "Cleaned up 1 worktree")
    two = run_outcome(finished(cleanup(["a", "b"])))
    assert two.headline == "Cleaned up 2 worktrees"


def test_a_return_with_true_flags_did_something_and_an_empty_one_is_idle() -> None:
    answered: Record = {"approved": True, "answered": True, "problem": ""}
    outcome = run_outcome(finished(answered))
    assert (outcome.kind, outcome.headline) == ("scripted", "approved, answered")
    listed = run_outcome(finished({"filed": [{"issue": 3}], "commented": []}))
    assert (listed.kind, listed.headline) == ("scripted", "")
    empty = run_outcome(finished({"filed": [], "ok": False, "count": 0, "map": {}}))
    assert (empty.kind, empty.headline) == ("idle", "Returned nothing")


def test_a_run_did_work_only_when_it_paid_for_a_model() -> None:
    # A pbi queue that started a worker ran scripts; the worker it started
    # called the model and did the work.
    value: Record = {"issue": 148, "reason": "#148 is built by worker run 4191e215"}
    started = run_outcome(finished(value))
    assert (started.kind, started.issue, started.cost) == ("scripted", 148, None)
    built = run_outcome(finished(value, cost=2.5))
    assert (built.kind, built.issue, built.cost) == ("worked", 148, 2.5)
    # Cost alone never turns an idle check into work.
    idle: Record = {"reason": "idle: no root waits for the refine queue"}
    assert run_outcome(finished(idle, cost=0.3)).kind == "idle"
    assert run_outcome(finished(value, cost=0)).kind == "scripted"


def test_a_run_that_returned_nothing_worked_only_if_it_paid_for_a_model() -> None:
    assert run_outcome(finished(None, cost=0.5)).kind == "worked"
    assert run_outcome(finished(None)).kind == "unclear"
    assert run_outcome(finished(None, cost=0)).kind == "unclear"


def test_a_failed_run_names_its_cause_and_whether_it_was_the_network() -> None:
    limited = node_failed(
        "root__route",
        "Bash node 'root__route' failed [exit 2]: gh: API rate limit exceeded",
    )
    run = finished(None, status="failed", error=NESTED)
    outcome = run_outcome(run, [limited])
    assert outcome.kind == "failed"
    assert outcome.headline == "GitHub's API rate limit ran out"
    assert (outcome.cause_node, outcome.transient) == ("root__route", True)


def test_a_cancelled_run_keeps_the_failure_that_came_before() -> None:
    broke = node_failed("preflight", "Bash node 'preflight' failed [exit 2]: no Status")
    outcome = run_outcome(finished(None, status="cancelled", error=NESTED), [broke])
    assert outcome.kind == "cancelled"
    assert (outcome.headline, outcome.transient) == ("no Status", False)
    assert outcome.cause_node == "preflight"


def test_a_completed_run_whose_outcome_is_failed_failed() -> None:
    broke = node_failed("pick", "Bash node 'pick' failed [exit 2]: no Status")
    run = finished({"reason": "moved #12"}, cost=1.5)
    run["outcome"] = "failed"
    outcome = run_outcome(run, [broke])
    assert (outcome.kind, outcome.headline, outcome.cost) == (
        "failed",
        "no Status",
        1.5,
    )
    run["outcome"] = "succeeded"
    assert run_outcome(run, [broke]).kind == "worked"


def test_a_queue_that_found_itself_already_running_did_no_work() -> None:
    # The build, merge and refine queues return no state, only a "busy:" reason.
    close: Record = {
        "parked": False,
        "issue": None,
        "reason": "busy: pbi-merge-queue is already running (a00d1527)",
        "steps": [],
    }
    closed = run_outcome(finished(close))
    assert (closed.kind, closed.headline) == (
        "idle",
        "pbi-merge-queue is already running (a00d1527)",
    )
    # The discovery, upkeep and daily-review runs return state "busy" with a
    # reason that has no prefix.
    report: Record = {
        "state": "busy",
        "reason": "pbi-discovery-queue is already running (run-9)",
        "filed": [],
    }
    reported = run_outcome(finished(report))
    assert (reported.kind, reported.headline) == (
        "idle",
        "pbi-discovery-queue is already running (run-9)",
    )


def test_only_a_reason_that_starts_with_idle_and_a_colon_is_idle() -> None:
    restarted = run_outcome(finished({"reason": "Idle runner restarted, #12 rebuilt"}))
    assert (restarted.kind, restarted.headline) == (
        "scripted",
        "Idle runner restarted, #12 rebuilt",
    )
    assert run_outcome(finished({"reason": " IDLE : nothing"})).kind == "idle"


def test_a_failure_with_no_error_text_has_no_headline() -> None:
    outcome = run_outcome(finished(None, status="failed"))
    assert (outcome.kind, outcome.headline, outcome.cause_node) == ("failed", "", None)


def test_a_running_run_is_active_and_an_odd_shape_is_unclear() -> None:
    assert run_outcome({"status": "running"}).kind == "active"
    odd: Record = {"status": "completed", "terminal_record": "?", "metadata": []}
    assert run_outcome(odd).kind == "unclear"


def test_an_outcome_reads_as_json() -> None:
    value: Record = {"reason": "done", "steps": [{"owner": "fix", "blocked": "ci"}]}
    assert run_outcome(finished(value)).to_json() == {
        "kind": "scripted",
        "headline": "done",
        "issue": None,
        "causeNode": None,
        "causeDetail": "",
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
