from __future__ import annotations

import hashlib
import json
from pathlib import Path

import httpx2
import pytest

from beehaiive.archon.cli import ArchonCliError, CliResult
from beehaiive.routes.archon_tools.workflows import _CHECKING
from tests.archon_fakes import ACTION, Handler, archon_harness, printed

NO_SUCH = {"error": "No workflow has that name."}

BUILD = """\
name: build
description: |
  Builds one issue.

  It runs the helper after picking.
nodes:
  # Picks the issue to build.
  - id: pick
    prompt: Pick the next issue.
  - id: run-helper
    depends_on: [pick]
    include: helper
"""

HELPER = """\
name: helper
description: Helps the build.
nodes:
  - id: step
    prompt: Do the step.
"""

# Archon's /api/workflows: one workflow that has a file in the home, two it
# ships or finds elsewhere, and entries the page cannot use.
LISTING: dict[str, object] = {
    "workflows": [
        {"workflow": {"name": "build", "description": "Archon's copy."}},
        {"workflow": {"name": "archon-fix", "description": "Fixes.\n\nLonger."}},
        {
            "workflow": {"name": "archon-assist", "description": "Answers."},
            "source": "project",
        },
        {"workflow": {"description": "A workflow with no name."}},
        "not an object",
    ]
}

AUTHORED: dict[str, object] = {
    "name": "archon-assist",
    "description": "Answers a question.",
    "nodes": [
        {"id": "ask", "prompt": "Answer the question."},
        {"id": "fix", "command": "archon-fix", "depends_on": ["ask"]},
    ],
}
# The same workflow with its includes opened up, as Archon also serves it.
INLINED: dict[str, object] = {
    "name": "archon-assist",
    "nodes": [{"id": "ask", "prompt": "Answer."}, {"id": "helper.step"}],
}


def sample_pack(home: Path) -> dict[str, Path]:
    """A pack whose manifest names `build` its entrypoint; `build` includes
    `helper`."""
    pack = home / "workflows" / "sample"
    files = {
        "build": pack / "build" / "build.yaml",
        "helper": pack / "helper" / "helper.yaml",
    }
    for name, text in (("build", BUILD), ("helper", HELPER)):
        files[name].parent.mkdir(parents=True)
        files[name].write_text(text, "utf-8")
    manifest = {"name": "sample", "entrypoints": {"build": "build/build.yaml"}}
    (pack / "archon-plugin.json").write_text(json.dumps(manifest), "utf-8")
    return files


def answering(replies: dict[str, object]) -> Handler:
    """Archon answering each path with its reply, and 404 for any other."""

    def handler(request: httpx2.Request) -> httpx2.Response:
        reply = replies.get(request.url.path)
        if reply is None:
            return httpx2.Response(404, json={"error": "not here"})
        return httpx2.Response(200, json=reply)

    return handler


def down(request: httpx2.Request) -> httpx2.Response:
    raise httpx2.ConnectError("refused", request=request)


def failing(_request: httpx2.Request) -> httpx2.Response:
    return httpx2.Response(500, json={"error": "boom"})


def garbled(_request: httpx2.Request) -> httpx2.Response:
    return httpx2.Response(200, content=b"<html>oops</html>")


def test_the_list_adds_the_workflows_archon_bundles(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path, answering({"/api/workflows": LISTING}))
    sample_pack(harness.home)

    answer = harness.client.get("/api/archon/workflows")

    assert answer.status_code == 200
    listed = answer.json()
    assert [row["name"] for row in listed["workflows"]] == ["build", "helper"]
    # `build` has a file, so it is not listed again as bundled.
    assert listed["bundled"] == [
        {"name": "archon-assist", "description": "Answers.", "source": "project"},
        {"name": "archon-fix", "description": "Fixes.", "source": "bundled"},
    ]
    assert listed["archonAnswered"] is True
    assert [request.url.path for request in harness.seen] == ["/api/workflows"]


@pytest.mark.parametrize("handler", [down, failing], ids=["down", "error"])
def test_the_list_still_shows_the_files_when_archon_does_not_answer(
    tmp_path: Path, handler: Handler
) -> None:
    harness = archon_harness(tmp_path, handler)
    sample_pack(harness.home)

    answer = harness.client.get("/api/archon/workflows")

    assert answer.status_code == 200
    listed = answer.json()
    assert [row["name"] for row in listed["workflows"]] == ["build", "helper"]
    assert listed["bundled"] == []
    assert listed["archonAnswered"] is False


def test_a_listing_that_is_not_json_lists_nothing_bundled(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path, garbled)

    listed = harness.client.get("/api/archon/workflows").json()

    assert listed == {"workflows": [], "bundled": [], "archonAnswered": True}


def test_a_workflow_with_a_file_is_mapped_from_the_file(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path)
    files = sample_pack(harness.home)

    answer = harness.client.get("/api/archon/workflows/build")

    assert answer.status_code == 200
    mapped = answer.json()
    assert {key: mapped[key] for key in ("name", "source", "file", "pack")} == {
        "name": "build",
        "source": "global",
        "file": "sample/build/build.yaml",
        "pack": "sample",
    }
    assert mapped["entrypoint"] is True
    assert mapped["error"] is None
    assert mapped["hash"] == hashlib.sha256(files["build"].read_bytes()).hexdigest()
    assert [node["id"] for node in mapped["nodes"]] == ["pick", "run-helper"]
    # The comment above a node is what Archon's own viewer drops.
    assert mapped["nodes"][0]["why"] == "Picks the issue to build."
    assert harness.seen == []


def test_an_included_workflow_names_what_includes_it(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path)
    sample_pack(harness.home)

    mapped = harness.client.get("/api/archon/workflows/helper").json()

    assert mapped["includedBy"] == ["build"]
    assert mapped["entrypoint"] is False
    assert [node["id"] for node in mapped["nodes"]] == ["step"]


def test_a_bundled_workflow_is_mapped_as_written(tmp_path: Path) -> None:
    reply = {"workflow": INLINED, "authored": AUTHORED, "source": "project"}
    harness = archon_harness(
        tmp_path, answering({"/api/workflows/archon-assist": reply})
    )

    answer = harness.client.get("/api/archon/workflows/archon-assist")

    assert answer.status_code == 200
    mapped = answer.json()
    # `authored` keeps each include as one node, so it wins over `workflow`.
    assert [node["id"] for node in mapped["nodes"]] == ["ask", "fix"]
    assert mapped["description"] == "Answers a question."
    assert {
        key: mapped[key]
        for key in (
            "name",
            "source",
            "file",
            "pack",
            "entrypoint",
            "includedBy",
            "hash",
            "error",
        )
    } == {
        "name": "archon-assist",
        "source": "project",
        "file": None,
        "pack": "",
        "entrypoint": False,
        "includedBy": [],
        "hash": None,
        "error": None,
    }
    # Archon serves no comments, so no node can say why it is there.
    assert [node["why"] for node in mapped["nodes"]] == ["", ""]


def test_a_bundled_workflow_without_its_authored_form_uses_the_inlined_one(
    tmp_path: Path,
) -> None:
    harness = archon_harness(
        tmp_path, answering({"/api/workflows/archon-assist": {"workflow": INLINED}})
    )

    mapped = harness.client.get("/api/archon/workflows/archon-assist").json()

    assert [node["id"] for node in mapped["nodes"]] == ["ask", "helper.step"]
    assert mapped["source"] == "bundled"


def test_a_name_is_escaped_on_its_way_to_archon(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path)

    answer = harness.client.get("/api/archon/workflows/caf%C3%A9")

    assert answer.status_code == 404
    assert [request.url.raw_path for request in harness.seen] == [
        b"/api/workflows/caf%C3%A9"
    ]


@pytest.mark.parametrize(
    "reply",
    [None, {}, {"authored": "not an object", "workflow": None}],
    ids=["archon-404", "empty", "no-definition"],
)
def test_a_name_neither_the_files_nor_archon_know_is_404(
    tmp_path: Path, reply: dict[str, object] | None
) -> None:
    replies: dict[str, object] = {} if reply is None else {"/api/workflows/x": reply}
    harness = archon_harness(tmp_path, answering(replies))
    sample_pack(harness.home)

    answer = harness.client.get("/api/archon/workflows/x")

    assert answer.status_code == 404
    assert answer.json() == NO_SUCH


def test_a_name_with_no_file_is_502_while_archon_is_down(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path, down)
    sample_pack(harness.home)

    answer = harness.client.get("/api/archon/workflows/archon-assist")
    with_file = harness.client.get("/api/archon/workflows/build")

    assert answer.status_code == 502
    assert answer.json() == {
        "error": "Archon is not answering, and only Archon knows the "
        "workflows it bundles."
    }
    # A workflow with a file needs nothing from Archon.
    assert with_file.status_code == 200


def test_a_name_with_no_file_is_502_while_archon_fails(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path, failing)

    answer = harness.client.get("/api/archon/workflows/archon-assist")

    # Archon's own failure is no sign that the name is unknown.
    assert answer.status_code == 502
    assert answer.json() == {"error": "Archon failed to load the workflow (HTTP 500)."}


def test_the_longest_name_is_accepted(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path)
    name = "a" * 128

    answer = harness.client.get(f"/api/archon/workflows/{name}")

    assert answer.status_code == 404
    assert [request.url.path for request in harness.seen] == [f"/api/workflows/{name}"]


@pytest.mark.parametrize(
    "name",
    ["-x", "--json", "_hidden", "a%20b", "a" * 129],
    ids=["option", "flag", "underscore", "space", "too-long"],
)
def test_a_name_that_could_misread_is_refused(tmp_path: Path, name: str) -> None:
    harness = archon_harness(tmp_path)

    mapped = harness.client.get(f"/api/archon/workflows/{name}")
    checked = harness.client.post(f"/api/archon/workflows/{name}/check", headers=ACTION)

    assert (mapped.status_code, mapped.json()) == (404, NO_SUCH)
    assert (checked.status_code, checked.json()) == (404, NO_SUCH)
    assert harness.seen == []
    assert harness.runner.calls == []


def checked(tmp_path: Path, result: CliResult) -> httpx2.Response:
    """The check route's answer for `build` when `archon validate` gives
    `result`. It runs exactly one fixed command, in Archon's home."""
    harness = archon_harness(tmp_path)
    harness.runner.answers["validate workflows"] = result
    answer = harness.client.post("/api/archon/workflows/build/check", headers=ACTION)
    assert harness.runner.calls == [
        [str(harness.home / "archon"), "validate", "workflows", "build", "--json"]
    ]
    assert harness.runner.cwds == [harness.home]
    return answer


def test_a_valid_workflow_checks_clean(tmp_path: Path) -> None:
    document: dict[str, object] = {
        "results": [
            {"workflowName": "helper", "valid": False, "issues": [{"message": "x"}]},
            {"workflowName": "build", "valid": True, "issues": []},
        ]
    }

    answer = checked(tmp_path, printed(document))

    assert answer.status_code == 200
    assert answer.json() == {"valid": True, "issues": []}


def test_an_invalid_workflow_is_decided_by_the_document_not_the_exit_code(
    tmp_path: Path,
) -> None:
    issues: list[object] = [
        {
            "level": "warning",
            "code": "unused_output",
            "nodeId": "pick",
            "field": "output_format",
            "message": "Nothing reads pick's output.",
            "hint": "Remove output_format.",
        },
        {
            "level": "error",
            "code": "unknown_dependency",
            "message": "Node 'assess' depends_on unknown node 'x'",
        },
        {"nodeId": None, "message": "The workflow has no nodes."},
        "not an object",
    ]
    document = {
        "results": [{"workflowName": "build", "valid": False, "issues": issues}]
    }

    answer = checked(tmp_path, CliResult(1, json.dumps(document), ""))

    assert answer.status_code == 200
    assert answer.json() == {
        "valid": False,
        "issues": [
            {
                "level": "warning",
                "code": "unused_output",
                "node": "pick",
                "field": "output_format",
                "message": "Nothing reads pick's output.",
                "hint": "Remove output_format.",
            },
            # No nodeId: the node is the first one the message names.
            {
                "level": "error",
                "code": "unknown_dependency",
                "node": "assess",
                "field": "",
                "message": "Node 'assess' depends_on unknown node 'x'",
                "hint": "",
            },
            {
                "level": "error",
                "code": "",
                "node": "",
                "field": "",
                "message": "The workflow has no nodes.",
                "hint": "",
            },
            {
                "level": "error",
                "code": "",
                "node": "",
                "field": "",
                "message": "",
                "hint": "",
            },
        ],
    }


@pytest.mark.parametrize(
    ("result", "error"),
    [
        (
            CliResult(1, "Error: archon crashed", "at main.ts:1"),
            "archon validate did not print JSON.",
        ),
        (CliResult(0, "[1, 2]", ""), "archon validate did not print JSON."),
        (
            printed({"ok": False, "error": "Workflow 'build' not found"}),
            "Workflow 'build' not found",
        ),
        (printed({"ok": False}), "archon validate failed."),
        (
            printed({"error": "Workflow 'build' not found", "available": ["x"]}),
            "Workflow 'build' not found",
        ),
        (
            printed({"results": [{"workflowName": "helper", "valid": True}]}),
            "archon validate did not report on build.",
        ),
    ],
    ids=[
        "not-json",
        "not-an-object",
        "failed",
        "failed-silently",
        "unknown-name",
        "not-reported",
    ],
)
def test_output_that_answers_nothing_is_a_502_with_what_archon_printed(
    tmp_path: Path, result: CliResult, error: str
) -> None:
    answer = checked(tmp_path, result)

    assert answer.status_code == 502
    assert answer.json() == {"error": error, "detail": result.output}


def test_an_archon_that_cannot_start_is_a_502(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path)
    harness.runner.error = ArchonCliError("archon was not found.")

    answer = harness.client.post("/api/archon/workflows/build/check", headers=ACTION)

    assert answer.status_code == 502
    assert answer.json() == {"error": "archon was not found.", "detail": ""}
    assert harness.runner.calls == [
        [str(harness.home / "archon"), "validate", "workflows", "build", "--json"]
    ]
    # A failed check lets the next one run.
    assert not _CHECKING.locked()


def test_a_check_is_refused_while_another_runs(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path)

    with _CHECKING:
        answer = harness.client.post(
            "/api/archon/workflows/build/check", headers=ACTION
        )

    assert answer.status_code == 409
    assert answer.json()["error"].startswith("Archon is already checking")
    assert harness.runner.calls == []


def test_a_check_needs_the_console_header(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path)

    answer = harness.client.post("/api/archon/workflows/build/check")

    assert answer.status_code == 403
    assert harness.runner.calls == []
