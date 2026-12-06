from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from beehaiive.archon.cli import CliResult
from beehaiive.records import Record
from tests.archon_fakes import ACTION, ArchonHarness, archon_harness, printed
from tests.test_archon_workflows import BUILD, sample_pack

ROUTE = "/api/archon/workflows/build/proposal"
CHANGED = BUILD.replace("name: build", "name: build\n# Claude was here.")
DRAFT = BUILD + "# An unsaved line of yours.\n"
_CLEAN: Record = {"results": [{"workflowName": "build", "valid": True, "issues": []}]}
CLEAN = printed(_CLEAN)
ASK: Record = {"instruction": "Add a comment.", "content": BUILD}


def harness_with_pack(tmp_path: Path) -> tuple[ArchonHarness, Path]:
    harness = archon_harness(tmp_path)
    build = sample_pack(harness.home)["build"]
    harness.runner.answers["validate"] = CLEAN
    return harness, build


def claude_writes(text: str, *others: str) -> Callable[[Path], None]:
    def edit(cwd: Path) -> None:
        (cwd / "build" / "build.yaml").write_text(text, "utf-8", newline="")
        for name in others:
            (cwd / name).write_text("stray", "utf-8")

    return edit


def test_claude_edits_a_copy_and_archon_checks_it(tmp_path: Path) -> None:
    harness, build = harness_with_pack(tmp_path)
    harness.claude.edit = claude_writes(CHANGED)

    answer = harness.client.post(ROUTE, json=ASK, headers=ACTION)

    assert answer.status_code == 200
    body = answer.json()
    assert body["state"] == "done"
    assert (body["proposed"], body["sent"]) == (CHANGED, BUILD)
    assert (body["explanation"], body["cost"], body["session"]) == ("Done.", 0.5, "s-1")
    assert body["check"]["valid"] is True
    assert body["others"] == []
    # Claude worked in a copy, so the live file is as it was, and the copy is gone.
    assert build.read_text("utf-8") == BUILD
    assert not (tmp_path / "proposal").exists()
    validate = harness.runner.calls[-1]
    assert validate[1:4] == ["validate", "workflows", "build"]
    assert validate[-2:] == ["--workflow-source", str(harness.claude.cwds[0])]


def test_claude_starts_from_your_draft_with_the_instruction_on_stdin(
    tmp_path: Path,
) -> None:
    harness, _ = harness_with_pack(tmp_path)
    seen: list[str] = []
    harness.claude.edit = lambda cwd: seen.append(
        (cwd / "build" / "build.yaml").read_text("utf-8", newline="")
    )

    harness.client.post(
        ROUTE, json={"instruction": "-rf everything", "content": DRAFT}, headers=ACTION
    )

    assert seen == [DRAFT]
    args = harness.claude.args[0][1:]
    assert "-rf everything" not in " ".join(args)
    assert "-rf everything" in harness.claude.stdins[0]
    assert "build/build.yaml" in harness.claude.stdins[0]
    for locked in ("--restricted", "--strict-mcp-config", "acceptEdits"):
        assert locked in args
    assert args[args.index("--tools") + 1] == "Read,Edit,Write,Glob,Grep"
    settings = harness.claude_home / "settings.json"
    assert args[args.index("--settings") + 1] == str(settings)
    assert harness.claude.envs[0] == {"PATH": "x", "CLAUDE_CONFIG_DIR": "c"}


def test_files_claude_changes_besides_the_workflow_are_named_not_kept(
    tmp_path: Path,
) -> None:
    harness, _ = harness_with_pack(tmp_path)
    harness.claude.edit = claude_writes(CHANGED, "notes.md")

    body = harness.client.post(ROUTE, json=ASK, headers=ACTION).json()

    assert body["others"] == ["notes.md"]
    assert not (harness.home / "workflows" / "pack" / "notes.md").exists()


def test_an_unchanged_file_is_not_sent_to_archon(tmp_path: Path) -> None:
    harness, _ = harness_with_pack(tmp_path)

    body = harness.client.post(ROUTE, json=ASK, headers=ACTION).json()

    assert (body["state"], body["proposed"], body["check"]) == ("done", BUILD, None)
    assert harness.runner.calls == []


@pytest.mark.parametrize(
    ("result", "said"),
    [
        (
            printed({"is_error": True, "result": "Out of budget"}),
            "Claude could not finish: Out of budget.",
        ),
        (CliResult(1, "", "boom\nmore"), "Claude stopped with no answer: boom"),
        (CliResult(1, "", ""), "Claude stopped with no answer (exit code 1)."),
    ],
    ids=["is-error", "plain-text", "silent"],
)
def test_a_failed_run_says_why(tmp_path: Path, result: CliResult, said: str) -> None:
    harness, _ = harness_with_pack(tmp_path)
    harness.claude.result = result

    body = harness.client.post(ROUTE, json=ASK, headers=ACTION).json()

    assert (body["state"], body["error"], body["proposed"]) == ("failed", said, None)


def test_a_failed_archon_check_keeps_the_proposal(tmp_path: Path) -> None:
    harness, _ = harness_with_pack(tmp_path)
    harness.runner.answers["validate"] = CliResult(1, "not json", "")
    harness.claude.edit = claude_writes(CHANGED)

    body = harness.client.post(ROUTE, json=ASK, headers=ACTION).json()

    assert (body["state"], body["proposed"]) == ("done", CHANGED)
    assert body["check"] == {
        "valid": None,
        "issues": [],
        "error": "archon validate did not print JSON.",
    }


def test_one_proposal_at_a_time_and_cancel_stops_it(tmp_path: Path) -> None:
    harness, _ = harness_with_pack(tmp_path)
    harness.claude.deferred = True

    first = harness.client.post(ROUTE, json=ASK, headers=ACTION)
    second = harness.client.post(ROUTE, json=ASK, headers=ACTION)

    assert first.json()["state"] == "running"
    assert second.status_code == 409
    assert harness.client.get(ROUTE).json()["id"] == first.json()["id"]
    harness.claude.pending.pop()()
    # The deferred work ran to its end, so the proposal is done, not running.
    assert harness.client.get(ROUTE).json()["state"] == "done"


def test_cancelling_a_running_proposal_kills_claude(tmp_path: Path) -> None:
    harness, _ = harness_with_pack(tmp_path)
    harness.claude.deferred = True
    harness.client.post(ROUTE, json=ASK, headers=ACTION)

    cancelled = harness.client.delete(ROUTE, headers=ACTION)
    harness.claude.pending.pop()()

    assert cancelled.json()["state"] == "cancelled"
    # Claude started after the cancel, so it is killed as soon as it starts.
    assert harness.claude.killed == 1
    assert harness.client.get(ROUTE).json()["state"] == "cancelled"
    assert harness.client.post(ROUTE, json=ASK, headers=ACTION).status_code == 200


def test_a_finished_proposal_can_be_forgotten(tmp_path: Path) -> None:
    harness, _ = harness_with_pack(tmp_path)
    harness.client.post(ROUTE, json=ASK, headers=ACTION)

    assert harness.client.delete(ROUTE, headers=ACTION).status_code == 200
    assert harness.client.get(ROUTE).status_code == 404
    assert harness.client.delete(ROUTE, headers=ACTION).status_code == 404


def test_another_workflow_sees_no_proposal(tmp_path: Path) -> None:
    harness, _ = harness_with_pack(tmp_path)
    harness.client.post(ROUTE, json=ASK, headers=ACTION)

    other = harness.client.get("/api/archon/workflows/helper/proposal")
    assert other.status_code == 404
    assert harness.client.get("/api/archon/workflows/-x/proposal").status_code == 404


@pytest.mark.parametrize(
    "body",
    [{"instruction": "", "content": BUILD}, {"instruction": "x" * 4001, "content": ""}],
    ids=["empty", "too-long"],
)
def test_a_malformed_ask_is_refused(tmp_path: Path, body: Record) -> None:
    harness, _ = harness_with_pack(tmp_path)

    assert harness.client.post(ROUTE, json=body, headers=ACTION).status_code == 422
    assert harness.claude.args == []


def test_a_blank_instruction_is_refused(tmp_path: Path) -> None:
    harness, _ = harness_with_pack(tmp_path)

    answer = harness.client.post(
        ROUTE, json={"instruction": "   ", "content": BUILD}, headers=ACTION
    )

    assert (answer.status_code, answer.json()) == (
        422,
        {"error": "Say what Claude should change."},
    )


def test_an_unknown_workflow_is_404(tmp_path: Path) -> None:
    harness, _ = harness_with_pack(tmp_path)

    answer = harness.client.post(
        "/api/archon/workflows/nope/proposal", json=ASK, headers=ACTION
    )

    assert answer.status_code == 404


def test_asking_needs_the_console_header(tmp_path: Path) -> None:
    harness, _ = harness_with_pack(tmp_path)

    assert harness.client.post(ROUTE, json=ASK).status_code == 403
    assert harness.client.delete(ROUTE).status_code == 403
    assert harness.claude.args == []
