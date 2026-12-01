from __future__ import annotations

import json
from pathlib import Path

import pytest

from beehaiive.archon.cli import CliResult
from tests.archon_fakes import (
    ACTION,
    BINDING,
    BINDING_FILE,
    archon_harness,
    form,
    printed,
    with_binding,
)


def test_a_binding_is_created_and_listed(tmp_path: Path) -> None:
    harness = with_binding(tmp_path)

    listing = harness.client.get("/api/archon/triggers/bindings").json()

    assert listing["directory"] == str(harness.home / "triggers")
    assert [b["name"] for b in listing["bindings"]] == ["repo-build-queue"]
    written = json.loads(
        (harness.home / "triggers" / "repo-build-queue.json").read_text("utf-8")
    )
    assert written["binding"]["runAsUserId"] == "u1"


def test_a_bad_binding_is_a_400(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path)

    answer = harness.client.post(
        "/api/archon/triggers/bindings",
        json=form(tmp_path, intervalSeconds=5),
        headers=ACTION,
    )

    assert answer.status_code == 400
    assert "once a minute" in answer.json()["error"]


def test_deleting_a_binding_removes_its_task_then_its_file(tmp_path: Path) -> None:
    harness = with_binding(tmp_path)
    scheduler = harness.scheduler_runner
    scheduler.answers["-Action List"] = printed([{"name": "Archon-repo-build-queue"}])
    scheduler.answers["-Action Remove"] = CliResult(0, "removed", "")

    deleted = harness.client.delete(BINDING, headers=ACTION).json()

    assert deleted == {"deleted": True, "unscheduled": True}
    assert not (harness.home / BINDING_FILE).exists()
    remove = scheduler.calls[-1]
    assert remove[remove.index("-Name") + 1] == "Archon-repo-build-queue"
    listing = harness.client.get("/api/archon/triggers/bindings").json()
    assert listing["bindings"] == []


def test_deleting_an_unscheduled_binding_touches_no_task(tmp_path: Path) -> None:
    harness = with_binding(tmp_path)
    scheduler = harness.scheduler_runner
    scheduler.answers["-Action List"] = printed([{"name": "Archon-other"}])

    deleted = harness.client.delete(BINDING, headers=ACTION).json()

    assert deleted == {"deleted": True, "unscheduled": False}
    assert not (harness.home / BINDING_FILE).exists()
    assert not any("Remove" in call for call in scheduler.calls)


def test_a_binding_whose_task_will_not_go_stays(tmp_path: Path) -> None:
    harness = with_binding(tmp_path)
    scheduler = harness.scheduler_runner
    scheduler.answers["-Action List"] = printed([{"name": "Archon-repo-build-queue"}])
    scheduler.answers["-Action Remove"] = CliResult(1, "", "Access denied")

    answer = harness.client.delete(BINDING, headers=ACTION)

    assert answer.status_code == 502
    assert answer.json()["detail"] == "Access denied"
    assert (harness.home / BINDING_FILE).is_file()


def test_a_file_that_will_not_delete_is_logged_not_echoed(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    harness = archon_harness(tmp_path, platform="linux")
    harness.client.post(
        "/api/archon/triggers/bindings", json=form(tmp_path), headers=ACTION
    )

    def refuse(_path: Path, missing_ok: bool = False) -> None:
        raise PermissionError(13, "Access is denied", "C:/hidden/binding.json")

    monkeypatch.setattr(Path, "unlink", refuse)
    answer = harness.client.delete(BINDING, headers=ACTION)

    assert answer.status_code == 500
    assert answer.json() == {
        "error": "The binding file could not be deleted. BeeHAIve's log has why."
    }
    assert "hidden" in caplog.text


def test_deleting_a_missing_or_misnamed_binding_is_a_404(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path)
    base = "/api/archon/triggers/bindings"

    missing = harness.client.delete(f"{base}/nope", headers=ACTION)
    bad_name = harness.client.delete(f"{base}/..bad", headers=ACTION)

    assert missing.status_code == 404 and bad_name.status_code == 404
    assert harness.scheduler_runner.calls == []


def test_deleting_a_binding_off_windows_asks_no_scheduler(tmp_path: Path) -> None:
    harness = archon_harness(tmp_path, platform="linux")
    harness.client.post(
        "/api/archon/triggers/bindings", json=form(tmp_path), headers=ACTION
    )

    deleted = harness.client.delete(BINDING, headers=ACTION).json()

    assert deleted == {"deleted": True, "unscheduled": False}
    assert harness.scheduler_runner.calls == []


def edits(cwd: Path, **changes: object) -> dict[str, object]:
    base = form(cwd)
    for fixed in ("name", "runAsUserId"):
        base.pop(fixed)
    return base | changes


def test_an_edit_changes_capacity_and_keeps_what_the_form_does_not_know(
    tmp_path: Path,
) -> None:
    harness = with_binding(tmp_path)
    path = harness.home / BINDING_FILE
    document = json.loads(path.read_text("utf-8"))
    document["binding"]["launch"]["discoveryCwd"] = str(tmp_path)
    document["schedule"]["runAtLoad"] = True
    path.write_text(json.dumps(document), "utf-8")

    edited = harness.client.put(
        BINDING, json=edits(tmp_path, capacity=4, overlap="queue"), headers=ACTION
    ).json()

    assert edited["rescheduled"] is False
    assert edited["binding"]["capacity"] == 4
    assert edited["binding"]["overlap"] == "queue"
    written = json.loads(path.read_text("utf-8"))
    assert written["binding"]["runAsUserId"] == "u1"
    assert written["binding"]["bindingId"] == "repo-build-queue"
    assert written["binding"]["launch"]["discoveryCwd"] == str(tmp_path)
    assert written["schedule"] == {"intervalSeconds": 1800, "runAtLoad": True}
    # Only the interval and folder live in the Windows task.
    assert harness.scheduler_runner.calls == []
    assert [p.name for p in path.parent.iterdir()] == ["repo-build-queue.json"]


def test_a_new_interval_reinstalls_the_bindings_windows_task(tmp_path: Path) -> None:
    harness = with_binding(tmp_path)
    scheduler = harness.scheduler_runner
    scheduler.answers["-Action List"] = printed([{"name": "Archon-repo-build-queue"}])
    scheduler.answers["-Action Install"] = CliResult(0, "installed", "")

    edited = harness.client.put(
        BINDING, json=edits(tmp_path, intervalSeconds=3600), headers=ACTION
    ).json()

    assert edited["rescheduled"] is True
    install = scheduler.calls[-1]
    assert install[install.index("-IntervalSeconds") + 1] == "3600"
    assert install[install.index("-Name") + 1] == "Archon-repo-build-queue"


def test_a_new_interval_without_a_task_schedules_nothing(tmp_path: Path) -> None:
    harness = with_binding(tmp_path)
    harness.scheduler_runner.answers["-Action List"] = printed([])

    edited = harness.client.put(
        BINDING, json=edits(tmp_path, intervalSeconds=3600), headers=ACTION
    ).json()

    assert edited["rescheduled"] is False
    assert edited["binding"]["intervalSeconds"] == 3600
    assert not any("Install" in call for call in harness.scheduler_runner.calls)


def test_a_task_that_will_not_reinstall_says_the_file_is_saved(tmp_path: Path) -> None:
    harness = with_binding(tmp_path)
    scheduler = harness.scheduler_runner
    scheduler.answers["-Action List"] = printed([{"name": "Archon-repo-build-queue"}])
    scheduler.answers["-Action Install"] = CliResult(1, "", "Access denied")

    answer = harness.client.put(
        BINDING, json=edits(tmp_path, intervalSeconds=3600), headers=ACTION
    )

    assert answer.status_code == 502
    assert "saved" in answer.json()["error"]
    assert answer.json()["detail"] == "Access denied"
    written = json.loads((harness.home / BINDING_FILE).read_text("utf-8"))
    assert written["schedule"]["intervalSeconds"] == 3600


def test_a_bad_edit_is_a_400_and_leaves_the_file(tmp_path: Path) -> None:
    harness = with_binding(tmp_path)
    before = (harness.home / BINDING_FILE).read_text("utf-8")

    answer = harness.client.put(
        BINDING, json=edits(tmp_path, capacity=0), headers=ACTION
    )

    assert answer.status_code == 400
    assert "Capacity" in answer.json()["error"]
    assert (harness.home / BINDING_FILE).read_text("utf-8") == before


def test_editing_a_missing_misnamed_or_broken_binding_is_refused(
    tmp_path: Path,
) -> None:
    harness = archon_harness(tmp_path)
    triggers = harness.home / "triggers"
    triggers.mkdir()
    (triggers / "loose.json").write_text("[]", "utf-8")
    base = "/api/archon/triggers/bindings"

    missing = harness.client.put(f"{base}/nope", json=edits(tmp_path), headers=ACTION)
    bad_name = harness.client.put(f"{base}/..bad", json=edits(tmp_path), headers=ACTION)
    loose = harness.client.put(f"{base}/loose", json=edits(tmp_path), headers=ACTION)

    assert missing.status_code == 404 and bad_name.status_code == 404
    assert loose.status_code == 400
    assert (triggers / "loose.json").read_text("utf-8") == "[]"


def test_an_edit_without_the_action_header_is_refused(tmp_path: Path) -> None:
    harness = with_binding(tmp_path)

    answer = harness.client.put(BINDING, json=edits(tmp_path, capacity=4))

    assert answer.status_code == 403
    written = json.loads((harness.home / BINDING_FILE).read_text("utf-8"))
    assert written["binding"]["capacity"] == 2
