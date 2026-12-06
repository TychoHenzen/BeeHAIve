"""The runs list asks BeeHAIve what each run did; finished runs are read once."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import httpx2

from beehaiive.archon.outcome_reader import OutcomeReader
from tests.archon_fakes import Handler, archon_harness

IDLE: dict[str, object] = {
    "status": "completed",
    "terminal_record": {
        "returns": {"value": {"state": "idle", "reason": "idle: nothing waits"}}
    },
}
RUNNING: dict[str, object] = {"status": "running"}
FAILED: dict[str, object] = {
    "status": "failed",
    "terminal_record": {"error": "DAG workflow 'q' completed with failures: {"},
}
PICK_FAILED: dict[str, object] = {
    "event_type": "node_failed",
    "event_order": 3,
    "step_name": "pick",
    "data": {
        "node": {"id": "pick"},
        "error": "Bash node 'pick' failed [exit 2]: {\n}\npbi.mjs: no Status field",
        "exit_code": 2,
    },
}


def archon(runs: dict[str, dict[str, object]]) -> Handler:
    def handle(request: httpx2.Request) -> httpx2.Response:
        run_id = request.url.path.rsplit("/", 1)[-1]
        if run_id == "broken":
            return httpx2.Response(200, content=b"not json")
        if run_id == "odd":
            return httpx2.Response(200, json={"run": "?"})
        if run_id == "down":
            raise httpx2.ConnectError("refused")
        run = runs.get(run_id)
        if run is None:
            return httpx2.Response(404, json={"error": "no such run"})
        events = [PICK_FAILED] if run is FAILED else []
        return httpx2.Response(200, content=json.dumps({"run": run, "events": events}))

    return handle


def test_each_run_gets_its_outcome_and_a_finished_one_is_read_once(
    tmp_path: Path,
) -> None:
    h = archon_harness(tmp_path, archon({"r1": IDLE, "r2": RUNNING}))
    first = h.client.get("/api/archon/runs/outcomes?ids=r1,r2,r1")
    assert first.status_code == 200
    outcomes = first.json()["outcomes"]
    assert outcomes["r1"]["kind"] == "idle"
    assert outcomes["r1"]["headline"] == "nothing waits"
    assert outcomes["r1"]["status"] == "completed"
    assert outcomes["r2"]["kind"] == "active"
    asked = [r.url.path for r in h.seen]
    assert asked == ["/api/workflows/runs/r1", "/api/workflows/runs/r2"]

    h.seen.clear()
    again = h.client.get("/api/archon/runs/outcomes?ids=r1,r2")
    assert again.json()["outcomes"]["r1"]["kind"] == "idle"
    # The finished run is kept; the running one is read again.
    assert [r.url.path for r in h.seen] == ["/api/workflows/runs/r2"]


def test_a_failed_run_says_why_from_the_node_that_failed(tmp_path: Path) -> None:
    h = archon_harness(tmp_path, archon({"r3": FAILED}))
    outcome = h.client.get("/api/archon/runs/outcomes?ids=r3").json()["outcomes"]["r3"]
    assert (outcome["kind"], outcome["causeNode"]) == ("failed", "pick")
    assert outcome["headline"] == "pbi.mjs: no Status field"


def test_a_failed_run_is_read_again_because_archon_can_still_change_it(
    tmp_path: Path,
) -> None:
    runs: dict[str, dict[str, object]] = {"r3": FAILED}
    h = archon_harness(tmp_path, archon(runs))
    assert h.client.get("/api/archon/runs/outcomes?ids=r3").json()["outcomes"]["r3"][
        "status"
    ] == ("failed")
    # Abandoning the failed run cancels it under the same id.
    runs["r3"] = {"status": "cancelled", "terminal_record": {}}
    again = h.client.get("/api/archon/runs/outcomes?ids=r3").json()["outcomes"]["r3"]
    assert (again["kind"], again["status"]) == ("cancelled", "cancelled")
    assert [r.url.path for r in h.seen] == ["/api/workflows/runs/r3"] * 2


def test_a_status_that_is_not_text_reads_as_unknown_not_an_error(
    tmp_path: Path,
) -> None:
    h = archon_harness(tmp_path, archon({"r4": {"status": ["completed"]}}))
    reply = h.client.get("/api/archon/runs/outcomes?ids=r4")
    assert reply.status_code == 200
    outcome = reply.json()["outcomes"]["r4"]
    assert (outcome["kind"], outcome["status"]) == ("active", None)


def test_a_run_archon_cannot_describe_is_left_out(tmp_path: Path) -> None:
    h = archon_harness(tmp_path, archon({"r1": IDLE}))
    reply = h.client.get("/api/archon/runs/outcomes?ids=gone,broken,odd,down,r1")
    assert reply.status_code == 200
    assert list(reply.json()["outcomes"]) == ["r1"]


def test_no_ids_is_an_empty_answer(tmp_path: Path) -> None:
    h = archon_harness(tmp_path)
    reply = h.client.get("/api/archon/runs/outcomes?ids= , ")
    assert reply.json() == {"outcomes": {}}
    assert h.seen == []


def test_a_value_that_is_not_a_run_id_is_refused(tmp_path: Path) -> None:
    h = archon_harness(tmp_path)
    for ids in ("../../health", "-rf", "a b"):
        reply = h.client.get("/api/archon/runs/outcomes", params={"ids": ids})
        assert reply.status_code == 400
    too_many = ",".join(f"r{n}" for n in range(201))
    reply = h.client.get("/api/archon/runs/outcomes", params={"ids": too_many})
    assert reply.status_code == 400
    assert h.seen == []


def test_the_kept_outcomes_are_bounded() -> None:
    runs = {f"r{n}": IDLE for n in range(3)}
    transport = httpx2.MockTransport(archon(runs))
    reader = OutcomeReader(
        httpx2.AsyncClient(transport=transport, base_url="http://a.test"), keep=2
    )
    found = asyncio.run(reader.outcomes(["r0", "r1", "r2"]))
    assert list(found) == ["r0", "r1", "r2"]
    assert list(reader._kept) == ["r1", "r2"]
