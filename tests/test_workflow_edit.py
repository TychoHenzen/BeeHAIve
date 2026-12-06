from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from beehaiive.archon.cli import CliResult
from beehaiive.records import as_dict, as_list
from beehaiive.routes.archon_tools.workflows import _CHECKING
from beehaiive.workflows import drafts
from beehaiive.workflows.library import MAX_BYTES
from tests.archon_fakes import (
    ACTION,
    ArchonHarness,
    archon_harness,
    printed,
    with_binding,
)
from tests.test_archon_workflows import BUILD, sample_pack

ROUTE = "/api/archon/workflows/build"
EDITED = BUILD + "  - id: report\n    depends_on: [run-helper]\n    prompt: Report.\n"
NO_ISSUES: list[object] = []
CLEAN = printed(
    {"results": [{"workflowName": "build", "valid": True, "issues": NO_ISSUES}]}
)
BROKEN = printed(
    {
        "results": [
            {
                "workflowName": "build",
                "filename": "build.yaml",
                "valid": False,
                "issues": [
                    {
                        "level": "error",
                        "message": "Node 'report' depends_on unknown node 'x'",
                    }
                ],
            }
        ]
    }
)


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def harness_with_pack(tmp_path: Path) -> tuple[ArchonHarness, Path]:
    harness = archon_harness(tmp_path)
    build = sample_pack(harness.home)["build"]
    return harness, build


def node_ids(mapped: object) -> list[object]:
    return [
        (as_dict(n) or {}).get("id")
        for n in as_list((as_dict(mapped) or {}).get("nodes"))
    ]


def test_a_preview_maps_the_draft_and_leaves_the_file(tmp_path: Path) -> None:
    harness, build = harness_with_pack(tmp_path)
    before = sha(build)

    answer = harness.client.post(
        f"{ROUTE}/preview", json={"content": EDITED}, headers=ACTION
    )

    assert answer.status_code == 200
    mapped = answer.json()
    assert node_ids(mapped) == ["pick", "run-helper", "report"]
    # The hash stays the file's own, which a save must start from.
    assert (mapped["hash"], mapped["file"]) == (before, "sample/build/build.yaml")
    assert sha(build) == before
    assert harness.runner.calls == []


def test_a_preview_of_broken_yaml_says_so(tmp_path: Path) -> None:
    harness, _build = harness_with_pack(tmp_path)

    answer = harness.client.post(
        f"{ROUTE}/preview", json={"content": "name: build\nnodes: [\n"}, headers=ACTION
    )

    assert answer.status_code == 200
    assert str(answer.json()["error"]).startswith("The file is not valid YAML")
    assert answer.json()["nodes"] == []


@pytest.mark.parametrize("name", ["no-such-flow", "-x"])
def test_a_preview_of_an_unknown_name_is_404(tmp_path: Path, name: str) -> None:
    harness, _build = harness_with_pack(tmp_path)

    answer = harness.client.post(
        f"/api/archon/workflows/{name}/preview", json={"content": ""}, headers=ACTION
    )

    assert answer.status_code == 404


def test_a_draft_is_checked_in_a_copy_of_its_pack(tmp_path: Path) -> None:
    harness, build = harness_with_pack(tmp_path)
    pack = build.parents[1]
    (pack / "node_modules" / "big").mkdir(parents=True)
    (pack / ".git").mkdir()
    seen: dict[str, object] = {}

    def look(command: list[str]) -> CliResult:
        folder = Path(command[command.index("--workflow-source") + 1])
        seen["folder"] = folder
        seen["draft"] = (folder / "build" / "build.yaml").read_text("utf-8")
        seen["helper"] = (folder / "helper" / "helper.yaml").exists()
        seen["left out"] = [(folder / n).exists() for n in ("node_modules", ".git")]
        return CLEAN

    harness.runner.handler = look
    before = sha(build)

    answer = harness.client.post(
        f"{ROUTE}/check-draft", json={"content": EDITED}, headers=ACTION
    )

    assert answer.json() == {"valid": True, "issues": []}
    assert (seen["draft"], seen["helper"], seen["left out"]) == (
        EDITED,
        True,
        [False, False],
    )
    assert harness.runner.cwds == [harness.home]
    assert harness.runner.calls[0][1:5] == ["validate", "workflows", "build", "--json"]
    # The copy is gone once Archon has answered, and the live file never changed.
    assert not Path(str(seen["folder"])).exists()
    assert sha(build) == before


def test_a_renamed_draft_is_checked_by_its_file_name(tmp_path: Path) -> None:
    harness, _build = harness_with_pack(tmp_path)
    harness.runner.answers["validate"] = CLEAN

    renamed = EDITED.replace("name: build", "name: built")
    answer = harness.client.post(
        f"{ROUTE}/check-draft", json={"content": renamed}, headers=ACTION
    )

    assert answer.json()["valid"] is True
    assert harness.runner.calls[0][3] == "build"


def test_a_draft_check_waits_for_no_other_check(tmp_path: Path) -> None:
    harness, _build = harness_with_pack(tmp_path)

    with _CHECKING:
        answer = harness.client.post(
            f"{ROUTE}/check-draft", json={"content": EDITED}, headers=ACTION
        )

    assert answer.status_code == 409
    assert harness.runner.calls == []


def test_a_pack_that_cannot_be_copied_is_a_500(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    harness, _build = harness_with_pack(tmp_path)

    def refuse(*_args: object, **_kwargs: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(drafts.shutil, "copytree", refuse)

    answer = harness.client.post(
        f"{ROUTE}/check-draft", json={"content": EDITED}, headers=ACTION
    )

    assert answer.status_code == 500
    assert answer.json()["error"].startswith("BeeHAIve could not copy")
    assert harness.runner.calls == []


def test_a_file_name_that_could_read_as_an_option_is_not_checked(
    tmp_path: Path,
) -> None:
    harness = archon_harness(tmp_path)
    odd = harness.home / "workflows" / "_odd.yaml"
    odd.parent.mkdir(parents=True)
    odd.write_text("name: odd\nnodes: []\n", "utf-8")

    answer = harness.client.post(
        "/api/archon/workflows/odd/check-draft", json={"content": ""}, headers=ACTION
    )

    assert answer.status_code == 400
    assert harness.runner.calls == []


def test_a_draft_archon_accepts_is_saved(tmp_path: Path) -> None:
    harness, build = harness_with_pack(tmp_path)
    harness.runner.answers["validate"] = CLEAN

    answer = harness.client.put(
        ROUTE, json={"content": EDITED, "baseHash": sha(build)}, headers=ACTION
    )

    assert answer.status_code == 200
    assert answer.json() == {"hash": sha(build), "name": "build", "issues": []}
    assert build.read_text("utf-8") == EDITED


def test_a_saved_rename_names_the_new_workflow(tmp_path: Path) -> None:
    harness, build = harness_with_pack(tmp_path)
    harness.runner.answers["validate"] = CLEAN

    renamed = EDITED.replace("name: build", "name: built")
    answer = harness.client.put(
        ROUTE, json={"content": renamed, "baseHash": sha(build)}, headers=ACTION
    )

    assert answer.json()["name"] == "built"
    assert harness.client.get("/api/archon/workflows/built").status_code == 200


def test_a_draft_archon_refuses_is_not_saved(tmp_path: Path) -> None:
    harness, build = harness_with_pack(tmp_path)
    harness.runner.answers["validate"] = BROKEN

    answer = harness.client.put(
        ROUTE, json={"content": EDITED, "baseHash": sha(build)}, headers=ACTION
    )

    assert answer.status_code == 422
    body = answer.json()
    assert body["error"] == "Archon would not load this draft, so it was not saved."
    assert (body["valid"], body["issues"][0]["node"]) == (False, "report")
    assert build.read_text("utf-8") == BUILD


def test_a_file_changed_since_it_was_loaded_is_not_overwritten(
    tmp_path: Path,
) -> None:
    harness, build = harness_with_pack(tmp_path)
    harness.runner.answers["validate"] = CLEAN
    loaded = sha(build)
    build.write_text(BUILD + "# Someone else's change.\n", "utf-8")

    answer = harness.client.put(
        ROUTE, json={"content": EDITED, "baseHash": loaded}, headers=ACTION
    )

    assert answer.status_code == 409
    assert answer.json()["hash"] == sha(build)
    assert build.read_text("utf-8").endswith("# Someone else's change.\n")


def test_a_rename_onto_another_workflow_is_refused(tmp_path: Path) -> None:
    harness, build = harness_with_pack(tmp_path)

    taken = EDITED.replace("name: build", "name: helper")
    answer = harness.client.put(
        ROUTE, json={"content": taken, "baseHash": sha(build)}, headers=ACTION
    )

    assert answer.status_code == 409
    assert answer.json() == {"error": "Another workflow is already named helper."}
    assert harness.runner.calls == []


def test_a_rename_of_an_included_workflow_is_refused(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path)
    helper = sample_pack(harness.home)["helper"]
    original = helper.read_text("utf-8")

    renamed = original.replace("name: helper", "name: helped")
    answer = harness.client.put(
        "/api/archon/workflows/helper",
        json={"content": renamed, "baseHash": sha(helper)},
        headers=ACTION,
    )

    assert answer.status_code == 409
    assert answer.json() == {
        "error": "helper cannot be renamed, because these start it by that "
        "name: workflow build. Change them first."
    }
    assert helper.read_text("utf-8") == original
    assert harness.runner.calls == []


def test_a_rename_of_a_bound_workflow_is_refused(tmp_path: Path) -> None:
    harness = with_binding(tmp_path)
    bound = harness.home / "workflows" / "archon-build-queue.yaml"
    bound.parent.mkdir(parents=True, exist_ok=True)
    bound.write_text(BUILD.replace("name: build", "name: archon-build-queue"), "utf-8")

    answer = harness.client.put(
        "/api/archon/workflows/archon-build-queue",
        json={
            "content": BUILD.replace("name: build", "name: q"),
            "baseHash": sha(bound),
        },
        headers=ACTION,
    )

    assert answer.status_code == 409
    assert "trigger binding repo-build-queue" in answer.json()["error"]


@pytest.mark.parametrize(
    "body",
    [
        {"content": EDITED, "baseHash": "not-a-hash"},
        {"content": EDITED},
        {"content": "x" * (MAX_BYTES + 1), "baseHash": "0" * 64},
        # Under the cap in characters, over it in UTF-8 bytes.
        {"content": chr(0xE9) * (MAX_BYTES // 2 + 1), "baseHash": "0" * 64},
    ],
    ids=["bad-hash", "no-hash", "too-long", "too-many-bytes"],
)
def test_a_malformed_save_is_refused(tmp_path: Path, body: dict[str, object]) -> None:
    harness, build = harness_with_pack(tmp_path)

    answer = harness.client.put(ROUTE, json=body, headers=ACTION)

    assert answer.status_code == 422
    assert build.read_text("utf-8") == BUILD
    assert harness.runner.calls == []


def test_a_save_needs_the_console_header(tmp_path: Path) -> None:
    harness, build = harness_with_pack(tmp_path)

    answer = harness.client.put(ROUTE, json={"content": EDITED, "baseHash": sha(build)})

    assert answer.status_code == 403
    assert build.read_text("utf-8") == BUILD
