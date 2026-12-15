"""Why a run failed, read from the node_failed events Archon really records.

Every error below is a trimmed copy of one a run on this machine produced.
"""

from __future__ import annotations

from beehaiive.archon.failure import Cause, failure_cause
from beehaiive.records import Record

NO_RUN: Record = {"status": "failed"}


def failed(order: int, node: str, error: str, **data: object) -> Record:
    return {
        "event_type": "node_failed",
        "event_order": order,
        "step_name": data.pop("step", node),
        "data": {"node": {"id": node}, "error": error, **data},
    }


def cause_of(*events: object) -> Cause:
    cause = failure_cause(NO_RUN, events)
    assert cause is not None
    return cause


def test_a_command_message_is_its_first_line() -> None:
    error = (
        "Bash node 'preflight' failed [exit 2]: pbi.mjs: the Project has no "
        "Status field\nsecond line"
    )
    cause = cause_of(failed(1, "preflight", error, exit_code=2))
    assert cause == Cause(
        "pbi.mjs: the Project has no Status field", "preflight", False
    )


def test_output_cut_from_the_front_reads_as_its_exit_code() -> None:
    tail = (
        'chon\\\\task-pbi-refine-queue-38bd8803"\n      },\n      {\n'
        '        "branch": "archon/task-pbi-refine-queue-6495a2a1",\n'
        '        "error": "merge check failed"\n      }\n    ]\n  }\n}'
    )
    error = f"Bash node 'cleanup' failed [exit 1]: {tail}"
    cut = failed(1, "cleanup", error, exit_code=1, node_output_truncated=True)
    assert cause_of(cut) == Cause("Exited with code 1", "cleanup", False)


def test_a_json_document_is_skipped_for_the_message_after_it() -> None:
    error = (
        "Bash node 'pick' failed [exit 2]: {\n"
        '  "output": "C:\\\\runs\\\\pbi\\\\snapshot.json",\n  "items": 15\n}\n'
        "closure apply failed: Project view must return a global ProjectV2 "
        'node ID beginning with PVT_. {"issue":12}\n'
        "pbi.mjs: Command failed: node closure.mjs apply"
    )
    cause = cause_of(failed(1, "pick", error, exit_code=2))
    assert cause.text == (
        "closure apply failed: Project view must return a global ProjectV2 "
        'node ID beginning with PVT_. {"issue":12}'
    )


def test_a_script_reads_its_stderr_and_skips_a_cut_first_line() -> None:
    stderr = (
        '3110d14f","msg":"env_remove_failed"}\n'
        "  Failed: archon/task-a (Command failed: git worktree remove\n"
        "fatal: working trees containing submodules cannot be moved or removed\n"
    ).ljust(1000)
    error = (
        f"Script node 'merged' failed [exit 1]: [stderr]\n{stderr}\n"
        "[stdout]\nFinding environments with merged branches..."
    )
    cause = cause_of(failed(1, "merged", error))
    assert cause.text == (
        "fatal: working trees containing submodules cannot be moved or removed"
    )


def test_a_whole_stderr_keeps_its_first_line() -> None:
    error = (
        "Script node 'record' failed [exit 1]: [stderr]\nError: the lock is held\n"
        "[stdout]\nStarting"
    )
    assert cause_of(failed(1, "record", error)).text == "Error: the lock is held"


def test_a_script_with_no_message_reads_its_exit_code_from_the_error() -> None:
    error = "Script node 'merged' failed [exit 3]: [stderr]\n    at main (x.js:1)"
    assert cause_of(failed(1, "merged", error)).text == "Exited with code 3"


def test_the_first_node_to_fail_decides_and_its_last_attempt_says_why() -> None:
    first = "Node 'root__refine' failed: provider reported transient: overloaded"
    last = "Node 'root__refine' failed: the model stopped after 40 turns"
    events: list[object] = [
        failed(
            30, "roots", "Loop-group node 'roots' failed", failure_kind="child_failed"
        ),
        failed(26, "close", "Bash node 'close' failed [exit 2]: rate limit"),
        failed(10, "root__refine", first, step="roots.steps.root__refine"),
        failed(
            25, "steps", "Loop-group node 'steps' failed", failure_kind="child_failed"
        ),
        failed(12, "root__refine", last, step="roots.steps.root__refine"),
        failed(20, "root__step", "Node 'root__step' reads '$root__refine.output'"),
        "not an event",
        {"event_type": "node_started", "event_order": 1},
    ]
    cause = cause_of(*events)
    assert cause == Cause("the model stopped after 40 turns", "root__refine", False)


def test_a_loop_group_that_ran_out_of_rounds_is_the_cause() -> None:
    error = (
        "Loop-group node 'rounds' exceeded max iterations (2) without a passing "
        "'until_bash' check"
    )
    cause = cause_of(failed(1, "rounds", error, failure_kind="max_iterations"))
    assert cause.text == error


def test_the_network_and_github_read_as_a_known_transient_cause() -> None:
    model = "Node 'root__refine' failed: provider reported transient: API Error"
    github = (
        "Bash node 'preflight' failed [exit 2]: pbi.mjs: gh cannot read the "
        "repository (gh repo view: error connecting to api.github.com)"
    )
    limit = "Bash node 'pick' failed [exit 2]: gh: API rate limit exceeded"
    assert cause_of(failed(1, "root__refine", model)) == Cause(
        "The model API could not be reached", "root__refine", True
    )
    assert (
        cause_of(failed(1, "preflight", github)).text == "GitHub could not be reached"
    )
    assert cause_of(failed(1, "pick", limit)).text == "GitHub's API rate limit ran out"


SNAPSHOT = (
    "Bash node 'pick' failed [exit 2]: closure snapshot failed: closure "
    "snapshot read failed: repos/o/r/issues/549/comments?per_page=100: Get "
    '"https://api.github.com/repos/o/r/issues/549/comments?per_page=100": {}\n'
    "pbi.mjs: Command failed: node closure.mjs snapshot --repository=o/r"
)


def test_a_request_to_github_that_got_no_answer_is_transient() -> None:
    for error in (
        "unexpected EOF",
        "EOF",
        "net/http: TLS handshake timeout",
        "dial tcp 140.82.121.6:443: i/o timeout",
        "context deadline exceeded (Client.Timeout exceeded while awaiting headers)",
        "read tcp 10.0.0.2:51234->140.82.121.6:443: wsarecv: An existing "
        "connection was forcibly closed by the remote host. connection reset",
        "dial tcp: lookup api.github.com: no such host",
        "dial tcp 140.82.121.6:443: connect: connection refused",
    ):
        cause = cause_of(failed(1, "pick", SNAPSHOT.format(error)))
        assert cause == Cause("GitHub could not be reached", "pick", True), error


def test_an_answer_github_gave_stays_a_real_failure() -> None:
    not_found = (
        "Bash node 'pick' failed [exit 1]: gh: Not Found (HTTP 404)\n"
        "GET https://api.github.com/repos/o/r/issues/9: 404 Not Found"
    )
    certificate = SNAPSHOT.format("tls: failed to verify certificate: x509")
    assert cause_of(failed(1, "pick", not_found)) == Cause(
        "gh: Not Found (HTTP 404)", "pick", False
    )
    assert not cause_of(failed(1, "pick", certificate)).transient
    limit = SNAPSHOT.format("API rate limit exceeded for user ID 1, timeout later")
    assert cause_of(failed(1, "pick", limit)).text == "GitHub's API rate limit ran out"


def test_a_transient_failure_kind_marks_an_unknown_message_transient() -> None:
    by_kind = failed(1, "a", "Node 'a' failed: busy", failure_kind="transient")
    assert cause_of(by_kind) == Cause("busy", "a", True)
    by_provider = failed(
        1, "b", "Node 'b' failed: busy", provider_failure={"class": "transient"}
    )
    assert cause_of(by_provider).transient


def test_an_event_with_no_data_still_names_a_failure() -> None:
    assert cause_of({"event_type": "node_failed"}) == Cause("Failed", None, False)


def test_a_long_message_is_cut_to_one_line_and_kept_whole_as_detail() -> None:
    cause = cause_of(failed(1, "x", "Node 'x' failed: " + "y" * 300))
    assert len(cause.text) == 160 and cause.text.endswith("...")
    assert cause.detail == "y" * 300
    short = cause_of(failed(1, "x", "Node 'x' failed: busy"))
    assert short.detail == ""
    endless = cause_of(failed(1, "x", "Node 'x' failed: " + "y" * 1500))
    assert len(endless.detail) == 1200 and endless.detail.endswith("...")


# Both from pbi queue runs of 2026-12-15, when gh's token had lost a scope.
SCOPE = (
    "Your token has not been granted the required scopes to execute this "
    "query. The 'projectsV2' field requires one of the following scopes: "
    "['read:project'], but your token has only been granted the: ['gist', "
    "'read:org', 'repo', 'workflow'] scopes."
)


def test_a_token_without_a_scope_says_how_to_add_it() -> None:
    message = f"pick reads the whole Project: gh could not read GitHub: gh: {SCOPE}"
    error = f"Bash node 'pick' failed [exit 2]: {message}\nYour token again"
    cause = cause_of(failed(1, "pick", error, exit_code=2))
    assert cause == Cause(
        "gh's token may not change Project boards. "
        "To allow it, run: gh auth refresh -h github.com -s project",
        "pick",
        False,
    )
    assert cause.detail == message
    other = error.replace("read:project", "read:packages")
    assert cause_of(failed(1, "pick", other, exit_code=2)).text == (
        "gh's token lacks the read:packages scope. "
        "To add it, run: gh auth refresh -s read:packages"
    )


def test_a_refused_project_change_names_the_same_scope() -> None:
    refused = "gh: Must have admin rights to Repository. (HTTP 403)"
    filing = f"adding the issue to Project 14 failed: {refused}"
    cause = cause_of(failed(1, "apply", f"Bash node 'apply' failed: {filing}"))
    assert cause.text.endswith("gh auth refresh -h github.com -s project")
    assert not cause.transient
    elsewhere = cause_of(failed(1, "apply", f"Bash node 'apply' failed: {refused}"))
    assert "gh auth refresh" not in elsewhere.text


def test_a_dropped_connection_is_known_in_the_words_of_windows_and_git() -> None:
    # From the runs an outage failed on 2026-12-15.
    tcp = "read tcp 10.0.0.2:1->140.82.121.5:443"
    errors = (
        f'Post "https://api.github.com/graphql": {tcp}: wsarecv: An existing '
        "connection was forcibly closed by the remote host.",
        "fatal: unable to access 'https://github.com/o/r.git/': "
        "Could not resolve host: github.com",
        "fatal: unable to access 'https://github.com/o/r.git/': "
        "Recv failure: Connection was reset",
    )
    for error in errors:
        cause = cause_of(failed(1, "pick", f"Bash node 'pick' failed: {error}"))
        assert cause == Cause("GitHub could not be reached", "pick", True), error


def test_output_of_the_kept_length_was_cut_even_without_the_mark() -> None:
    message = "closure snapshot failed: the Project has no Status field"
    start = "archon\\dod-guard\\scripts\\closure.mjs snapshot --repository=o/r"
    output = f"{start}\n{message}\n" + "detail line\n" * 200
    kept = output[:2000]
    error = f"Bash node 'pick' failed [exit 2]: {kept}"
    assert cause_of(failed(1, "pick", error, exit_code=2)).text == message
    whole = f"Bash node 'pick' failed [exit 2]: {output[:1999]}"
    assert cause_of(failed(1, "pick", whole, exit_code=2)).text == start.replace(
        "\\\\", "\\"
    )


def test_a_run_that_failed_before_any_node_reads_its_own_error() -> None:
    record: Record = {
        "error": "**Error:** Submodule initialization failed. Check credentials\n"
        "fatal: could not read Username",
        "first_failed_node": None,
    }
    run: Record = {"status": "failed", "terminal_record": record}
    cause = failure_cause(run)
    assert cause == Cause(
        "Submodule initialization failed. Check credentials", None, False
    )
    in_metadata: Record = {"status": "failed", "metadata": {"error": "ETIMEDOUT"}}
    assert failure_cause(in_metadata) == Cause(
        "The model API could not be reached", None, True
    )
    assert failure_cause({"terminal_record": {"error": "  "}}) is None
    assert failure_cause(NO_RUN) is None
