from __future__ import annotations

from datetime import UTC, datetime
from pathlib import Path

import pytest

from beehaiive.archon.cli import ArchonCli, ArchonCliError, CliResult
from beehaiive.burnup import REFRESH_SECONDS, BurnupReader
from tests.archon_fakes import FakeRunner, archon_harness, printed


def project(kind: str, key: str) -> dict[str, object]:
    """One row as `archon project list --json` prints it."""
    name = key.removeprefix("_folder/").removeprefix("_local/")
    return {
        "id": "0" * 32,
        "name": name,
        "kind": kind,
        "key": key,
        "path": f"C:\\code\\{name}",
        "baseBranch": None,
    }


PROJECTS = printed(
    {
        "ok": True,
        "projects": [
            project("repo", "o/b"),
            project("repo", "o/a"),
            project("folder", "_folder/notes"),
            # A git repository without a remote is a repo project too.
            project("repo", "_local/probe"),
        ],
    }
)
ISSUES = CliResult(
    0, "1 2026-01-01T10:00:00Z 2026-01-02T10:00:00Z\n2 2026-01-03T10:00:00Z null\n", ""
)
READ_AT = datetime(2026, 1, 4, 12, 0, 0, tzinfo=UTC)


def reader(gh: FakeRunner, now: list[float]) -> BurnupReader:
    archon = FakeRunner({"project list": PROJECTS})
    return BurnupReader(
        ArchonCli(Path("archon"), runner=archon),
        gh,
        clock=lambda: now[0],
        now=lambda: READ_AT,
    )


def test_reads_each_repository_project_and_waits_before_asking_again() -> None:
    gh = FakeRunner({"repos/o/": ISSUES})
    now = [0.0]
    burnup = reader(gh, now)
    first = burnup.read()
    assert first["repositories"] == [
        {
            "name": f"o/{name}",
            "url": f"https://github.com/o/{name}",
            "opened": ["2026-01-01", "2026-01-03"],
            "closed": ["2026-01-02"],
            "error": None,
        }
        for name in ("a", "b")
    ]
    burnup.read()
    assert len(gh.calls) == 2
    now[0] = REFRESH_SECONDS
    burnup.read()
    assert len(gh.calls) == 4


def test_a_later_read_asks_only_for_changed_issues_and_lays_them_over() -> None:
    gh = FakeRunner({"repos/o/": ISSUES})
    now = [0.0]
    burnup = reader(gh, now)
    burnup.read()
    assert all("since=" not in " ".join(call) for call in gh.calls)
    # Issue 2 was closed and issue 3 opened since the first read.
    gh.answers["repos/o/"] = CliResult(
        0,
        "2 2026-01-03T10:00:00Z 2026-01-05T09:00:00Z\n3 2026-01-05T08:00:00Z null\n",
        "",
    )
    now[0] = REFRESH_SECONDS
    rows = burnup.read()["repositories"]
    assert isinstance(rows, list)
    assert rows[0]["opened"] == ["2026-01-01", "2026-01-03", "2026-01-05"]
    assert rows[0]["closed"] == ["2026-01-02", "2026-01-05"]
    # Two minutes before the first read began.
    assert all("&since=2026-01-04T11:58:00Z" in " ".join(call) for call in gh.calls[2:])


def test_a_failed_read_keeps_the_last_answer_and_says_why() -> None:
    gh = FakeRunner({"repos/o/": ISSUES})
    now = [0.0]
    burnup = reader(gh, now)
    burnup.read()
    gh.answers["repos/o/"] = CliResult(1, "", "gh: API rate limit exceeded\nmore")
    now[0] = REFRESH_SECONDS
    rows = burnup.read()["repositories"]
    assert isinstance(rows, list)
    assert rows[0]["opened"] == ["2026-01-01", "2026-01-03"]
    assert rows[0]["error"] == "gh: API rate limit exceeded"


def test_a_project_list_without_keys_is_an_error_and_not_an_empty_page() -> None:
    row = project("repo", "o/a")
    del row["key"]
    archon = FakeRunner({"project list": printed({"ok": True, "projects": [row]})})
    burnup = BurnupReader(ArchonCli(Path("archon"), runner=archon), FakeRunner())
    with pytest.raises(ArchonCliError, match="did not name a project's repository"):
        burnup.read()


def test_the_route_answers_and_reports_a_broken_archon(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path)
    harness.runner.answers["project list"] = printed({"projects": []})
    assert harness.client.get("/api/burnup").json() == {"repositories": []}
    harness.runner.answers["project list"] = CliResult(1, "", "no database")
    failed = harness.client.get("/api/burnup")
    assert failed.status_code == 502
    assert failed.json()["error"] == "no database"
