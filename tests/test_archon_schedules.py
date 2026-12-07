from __future__ import annotations

import base64
import json
from datetime import datetime
from pathlib import Path
from typing import cast

from beehaiive.archon.cli import CliResult
from tests.archon_fakes import (
    ACTION,
    BINDING_FILE,
    QUIET,
    archon_harness,
    form,
    printed,
    with_binding,
)


def test_schedules_list_install_and_remove(tmp_path: Path) -> None:
    harness = with_binding(tmp_path)
    scheduler = harness.scheduler_runner
    scheduler.answers["-Action List"] = printed([{"name": "Archon-repo-build-queue"}])
    scheduler.answers["-Action Install"] = CliResult(0, "installed", "")
    scheduler.answers["-Action Remove"] = CliResult(0, "removed", "")
    path = "/api/archon/triggers/bindings/repo-build-queue/schedule"

    listed = harness.client.get("/api/archon/triggers/schedules").json()
    installed = harness.client.put(path, headers=ACTION).json()
    removed = harness.client.delete(path, headers=ACTION).json()

    assert listed == {"supported": True, "tasks": [{"name": "Archon-repo-build-queue"}]}
    assert installed == {"installed": True}
    assert removed == {"removed": True, "stop": QUIET}
    (install,) = [call for call in scheduler.calls if "Install" in call]
    assert install[install.index("-IntervalSeconds") + 1] == "1800"
    assert install[install.index("-WorkingDirectory") + 1] == str(tmp_path)


def test_scheduling_off_windows_says_so(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path, platform="linux")

    listed = harness.client.get("/api/archon/triggers/schedules").json()

    assert listed == {"supported": False, "tasks": []}


def test_schedule_errors_map_to_status_codes(tmp_path: Path) -> None:
    harness = with_binding(tmp_path)
    triggers = harness.home / "triggers"
    (triggers / "loose.json").write_text(json.dumps({"binding": {}}), "utf-8")
    harness.scheduler_runner.answers["-Action"] = CliResult(1, "", "Access denied")
    base = "/api/archon/triggers/bindings"

    missing = harness.client.put(f"{base}/nope/schedule", headers=ACTION)
    loose = harness.client.put(f"{base}/loose/schedule", headers=ACTION)
    denied = harness.client.put(f"{base}/repo-build-queue/schedule", headers=ACTION)
    bad_name = harness.client.delete(f"{base}/..bad/schedule", headers=ACTION)
    remove_denied = harness.client.delete(
        f"{base}/repo-build-queue/schedule", headers=ACTION
    )
    list_denied = harness.client.get("/api/archon/triggers/schedules")

    assert missing.status_code == 404
    assert loose.status_code == 400
    assert denied.status_code == 502 and denied.json()["detail"] == "Access denied"
    assert bad_name.status_code == 404
    assert remove_denied.status_code == 502
    assert list_denied.status_code == 502


SWITCH = "/api/archon/triggers/schedules"


def sent_specs(call: list[str]) -> list[dict[str, object]]:
    decoded = json.loads(base64.b64decode(call[call.index("-Spec") + 1]))
    return [cast(dict[str, object], spec) for spec in decoded]


def test_enabling_switches_only_bindings_that_can_be_scheduled(tmp_path: Path) -> None:
    harness = with_binding(tmp_path)
    (harness.home / "triggers" / "loose.json").write_text("{}", "utf-8")
    scheduler = harness.scheduler_runner
    scheduler.answers["-Action List"] = printed([])
    scheduler.answers["-Action Apply"] = printed(
        [{"name": "Archon-repo-build-queue", "state": "Ready"}]
    )
    names = ["repo-build-queue", "nope", "loose", "repo-build-queue"]

    answer = harness.client.put(
        SWITCH, json={"names": names, "enabled": True}, headers=ACTION
    )

    assert answer.json() == {
        "results": [
            {"name": "repo-build-queue", "state": "Ready"},
            {"name": "nope", "error": "No such binding."},
            {
                "name": "loose",
                "error": "The binding needs launch.cwd and schedule.intervalSeconds.",
            },
        ]
    }
    (call,) = [call for call in scheduler.calls if "Apply" in call]
    (spec,) = sent_specs(call)
    # The task is new, so it carries the first start BeeHAIve picked for it.
    assert datetime.fromisoformat(str(spec.pop("startAt"))).tzinfo is not None
    assert spec == {
        "name": "Archon-repo-build-queue",
        "enabled": True,
        "config": str(harness.home / BINDING_FILE),
        "workingDirectory": str(tmp_path),
        "intervalSeconds": 1800,
    }


def test_disabling_reaches_any_binding_file_and_names_a_silent_one(
    tmp_path: Path,
) -> None:
    harness = with_binding(tmp_path)
    (harness.home / "triggers" / "loose.json").write_text("{}", "utf-8")
    scheduler = harness.scheduler_runner
    scheduler.answers["-Action Apply"] = printed(
        [{"name": "Archon-loose", "state": "Absent"}]
    )

    answer = harness.client.put(
        SWITCH,
        json={"names": ["repo-build-queue", "loose"], "enabled": False},
        headers=ACTION,
    )

    # A task with no report may still fire, so only the one now absent has
    # its queued starts withdrawn.
    assert answer.json()["results"] == [
        {
            "name": "repo-build-queue",
            "error": "Task Scheduler did not report on this binding.",
        },
        {"name": "loose", "state": "Absent", "stop": QUIET},
    ]
    specs = sent_specs(scheduler.calls[0])
    assert [(spec["name"], spec["enabled"]) for spec in specs] == [
        ("Archon-repo-build-queue", False),
        ("Archon-loose", False),
    ]


def off(*names: str) -> dict[str, object]:
    return {"names": list(names), "enabled": False}


def test_switch_errors_map_to_status_codes(tmp_path: Path) -> None:
    harness = with_binding(tmp_path)
    harness.scheduler_runner.answers["-Action Apply"] = CliResult(1, "", "denied")
    client = harness.client

    bad_name = client.put(
        SWITCH, json=off("repo-build-queue", "-Force"), headers=ACTION
    )
    unknown_only = client.put(SWITCH, json=off("nope"), headers=ACTION)
    denied = client.put(SWITCH, json=off("repo-build-queue"), headers=ACTION)
    many = off(*[f"b{n}" for n in range(501)])
    too_many = client.put(SWITCH, json=many, headers=ACTION)

    assert bad_name.status_code == 400
    assert unknown_only.json() == {
        "results": [{"name": "nope", "error": "No such binding."}]
    }
    # A refused batch still answers per binding, naming each one it held.
    assert denied.json() == {
        "results": [
            {
                "name": "repo-build-queue",
                "error": "Task Scheduler refused the change. denied",
            }
        ]
    }
    assert too_many.status_code == 422
    # Only the denied request reached Task Scheduler.
    assert len(harness.scheduler_runner.calls) == 1


def test_switching_off_windows_says_so(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path, platform="linux")
    made = harness.client.post(
        "/api/archon/triggers/bindings", json=form(tmp_path), headers=ACTION
    )
    assert made.status_code == 200

    answer = harness.client.put(SWITCH, json=off("repo-build-queue"), headers=ACTION)

    assert answer.status_code == 502
    assert "only on Windows" in answer.json()["error"]
    assert harness.scheduler_runner.calls == []
