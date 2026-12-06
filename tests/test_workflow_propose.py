from __future__ import annotations

import os
import subprocess
import sys
import time
from collections.abc import Callable
from pathlib import Path

import pytest

from beehaiive.archon.cli import ArchonCliError, CliResult
from beehaiive.records import Record
from beehaiive.workflows.proposer import start_process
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
    assert validate[-2] == "--workflow-source"


def test_archon_checks_the_proposal_without_claudes_other_edits(
    tmp_path: Path,
) -> None:
    harness, _ = harness_with_pack(tmp_path)
    del harness.runner.answers["validate"]
    seen: list[tuple[str, bool]] = []

    def validate(command: list[str]) -> CliResult:
        source = Path(command[-1])
        workflow = (source / "build" / "build.yaml").read_text("utf-8")
        seen.append((workflow, (source / "notes.md").exists()))
        return CLEAN

    harness.runner.handler = validate
    harness.claude.edit = claude_writes(CHANGED, "notes.md")

    body = harness.client.post(ROUTE, json=ASK, headers=ACTION).json()

    # Only the workflow file is kept, so Archon sees a fresh copy of the pack
    # with the proposal in it and without the file Claude also wrote.
    assert seen == [(CHANGED, False)]
    assert body["check"]["valid"] is True


def test_a_removed_workflow_file_is_no_proposal(tmp_path: Path) -> None:
    harness, _ = harness_with_pack(tmp_path)
    harness.claude.edit = lambda cwd: (cwd / "build" / "build.yaml").unlink()

    body = harness.client.post(ROUTE, json=ASK, headers=ACTION).json()

    assert (body["state"], body["proposed"]) == ("failed", None)
    assert body["error"] == "Claude removed the workflow file."


def link_to(link: Path, folder: Path) -> None:
    """A link to `folder`: a symlink where allowed, else a Windows junction,
    which needs no privilege."""
    try:
        link.symlink_to(folder, target_is_directory=True)
        return
    except OSError:
        if sys.platform != "win32":
            raise
    made = subprocess.run(
        ["cmd", "/c", "mklink", "/J", str(link), str(folder)],
        capture_output=True,
        check=False,
    )
    if made.returncode != 0:
        pytest.skip("this machine does not let the test make a link")


def test_claudes_copy_leaves_the_packs_links_out(tmp_path: Path) -> None:
    harness, build = harness_with_pack(tmp_path)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "live.md").write_text("live", "utf-8")
    link_to(build.parent / "shared", outside)
    seen: list[bool] = []
    harness.claude.edit = lambda cwd: seen.append((cwd / "build" / "shared").exists())

    harness.client.post(ROUTE, json=ASK, headers=ACTION)

    # A link would let Claude's edit reach the file outside the copy.
    assert seen == [False]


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
    # The cancelled work has not yet left the shared folder, so a new
    # proposal waits for it.
    assert harness.client.post(ROUTE, json=ASK, headers=ACTION).status_code == 409
    harness.claude.pending.pop()()

    assert cancelled.json()["state"] == "cancelled"
    # Claude started after the cancel, so it is killed as soon as it starts.
    assert harness.claude.killed == 1
    assert harness.client.get(ROUTE).json()["state"] == "cancelled"
    assert harness.client.post(ROUTE, json=ASK, headers=ACTION).status_code == 200


SLEEPER = [sys.executable, "-c", "import time; time.sleep(60)"]


def test_a_stopped_process_ends_at_once(tmp_path: Path) -> None:
    running = start_process(SLEEPER, tmp_path, "", dict(os.environ))
    started = time.monotonic()

    running.kill()
    result = running.wait(30)

    assert result.code != 0
    assert time.monotonic() - started < 20


def test_a_process_that_runs_too_long_is_ended(tmp_path: Path) -> None:
    running = start_process(SLEEPER, tmp_path, "", dict(os.environ))

    with pytest.raises(ArchonCliError, match="Claude did not finish"):
        running.wait(0.5)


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
