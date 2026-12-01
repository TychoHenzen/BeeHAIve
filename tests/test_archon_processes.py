from __future__ import annotations

import socket
from pathlib import Path

from beehaiive.archon.cli import CliResult
from tests.archon_fakes import archon_harness


def test_processes_name_this_host_and_its_archon_pids(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path)
    listing = '"archon.exe","47492","Console","1","48.640 K"'
    harness.scheduler_runner.answers["tasklist"] = CliResult(0, listing, "")

    answer = harness.client.get("/api/archon/triggers/processes").json()

    assert answer == {"supported": True, "host": socket.gethostname(), "pids": [47492]}


def test_processes_off_windows_say_so_and_run_nothing(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path, platform="linux")

    answer = harness.client.get("/api/archon/triggers/processes").json()

    assert answer["supported"] is False and answer["pids"] == []
    assert harness.scheduler_runner.calls == []


def test_a_failed_process_listing_is_a_502(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path)
    harness.scheduler_runner.answers["tasklist"] = CliResult(1, "", "denied")

    assert harness.client.get("/api/archon/triggers/processes").status_code == 502
