from __future__ import annotations

import json
from pathlib import Path

from beehaiive.archon.cli import ArchonCliError, CliResult
from tests.archon_fakes import (
    ACTION,
    archon_harness,
    printed,
    with_binding,
)


def test_settings_say_where_archon_is(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path)

    settings = harness.client.get("/api/archon/settings").json()

    assert settings["url"] == "http://archon.test"
    assert settings["home"] == str(harness.home)
    assert settings["defaultHome"] is False


def test_identity_comes_from_trigger_whoami(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path)
    harness.runner.answers["trigger whoami"] = printed({"runAsUserId": "u1"})

    assert harness.client.get("/api/archon/identity").json() == {
        "identity": {"runAsUserId": "u1"}
    }


def test_a_cli_failure_is_a_502_with_its_output(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path)
    harness.runner.answers["whoami"] = CliResult(1, "", "no database")

    answer = harness.client.get("/api/archon/identity")

    assert answer.status_code == 502
    assert answer.json() == {"error": "no database", "detail": "no database"}


def test_fire_runs_the_binding_file(tmp_path: Path) -> None:
    harness = with_binding(tmp_path)
    harness.runner.answers["trigger fire"] = CliResult(0, "admitted r1", "")

    fired = harness.client.post(
        "/api/archon/triggers/bindings/repo-build-queue/fire", headers=ACTION
    ).json()

    assert fired == {"ok": True, "code": 0, "output": "admitted r1"}
    config = str(harness.home / "triggers" / "repo-build-queue.json")
    assert harness.runner.calls[-1][1:] == ["trigger", "fire", "--config", config]
    # The same folder the scheduled task starts in.
    assert harness.runner.cwds[-1] == tmp_path


def test_fire_runs_without_a_folder_when_the_binding_has_none(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path)
    triggers = harness.home / "triggers"
    triggers.mkdir()
    (triggers / "loose.json").write_text(json.dumps({"binding": {}}), "utf-8")
    harness.runner.answers["trigger fire"] = CliResult(1, "", "Invalid timer")

    fired = harness.client.post(
        "/api/archon/triggers/bindings/loose/fire", headers=ACTION
    ).json()

    assert fired == {"ok": False, "code": 1, "output": "Invalid timer"}
    assert harness.runner.cwds == [None]


def test_firing_a_missing_binding_is_a_404(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path)

    answer = harness.client.post(
        "/api/archon/triggers/bindings/nope/fire", headers=ACTION
    )

    assert answer.status_code == 404
    assert answer.json()["error"] == "No such binding."
    assert harness.runner.calls == []


def test_a_fire_that_cannot_start_is_a_502(tmp_path: Path) -> None:
    harness = with_binding(tmp_path)
    harness.runner.error = ArchonCliError("archon was not found.")

    answer = harness.client.post(
        "/api/archon/triggers/bindings/repo-build-queue/fire", headers=ACTION
    )

    assert answer.status_code == 502


def test_receipts_are_listed_and_inspected(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path)
    harness.runner.answers["trigger list"] = printed([{"receiptId": "a1"}])
    harness.runner.answers["trigger inspect a1"] = printed({"status": "admitted"})
    harness.runner.answers["trigger inspect b2"] = CliResult(1, "", "No receipt b2")

    listed = harness.client.get("/api/archon/triggers/receipts?limit=5000").json()
    found = harness.client.get("/api/archon/triggers/receipts/a1").json()
    missing = harness.client.get("/api/archon/triggers/receipts/b2").json()

    assert listed == {"receipts": [{"receiptId": "a1"}]}
    assert harness.runner.calls[0][-3:] == ["--limit", "1000", "--json"]
    assert found == {"ok": True, "receipt": {"status": "admitted"}}
    assert missing == {"ok": False, "text": "No receipt b2"}


def test_a_receipt_id_cannot_look_like_an_option(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path)

    answer = harness.client.get("/api/archon/triggers/receipts/--help")

    assert answer.status_code == 400
    assert harness.runner.calls == []


def test_a_receipt_failure_is_a_502(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path)

    assert harness.client.get("/api/archon/triggers/receipts").status_code == 502
    harness.runner.error = ArchonCliError("archon was not found.")
    assert harness.client.get("/api/archon/triggers/receipts/a1").status_code == 502


def test_a_refusal_that_exits_0_is_an_error_not_an_answer(tmp_path: Path) -> None:
    # Archon's --json mode can print {"ok": false} and still exit 0. Read as
    # the answer, it would show as the receipt list or the run-as user.
    harness = archon_harness(tmp_path)
    refusal = CliResult(0, json.dumps({"ok": False, "error": "database is locked"}), "")
    harness.runner.answers["trigger list"] = refusal
    harness.runner.answers["trigger whoami"] = refusal

    listed = harness.client.get("/api/archon/triggers/receipts")
    identity = harness.client.get("/api/archon/identity")

    assert listed.status_code == identity.status_code == 502
    assert listed.json()["error"] == identity.json()["error"] == "database is locked"
