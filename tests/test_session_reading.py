"""How the session index reads transcripts as they grow, shrink and vanish."""

from __future__ import annotations

import os
import threading
import time
from datetime import timedelta
from pathlib import Path
from typing import cast

import pytest

from beehaiive.records import Record
from beehaiive.repos import RepoResolver
from beehaiive.session_tracker import SessionTracker
from beehaiive.sessions import SessionIndex
from beehaiive.view import STEP_LIMIT
from tests.session_fixture import SESSION, Clock, Runner, Tree, make_index, touch
from tests.session_fixture.goal_sdlc import goal_sdlc_tree
from tests.transcripts import (
    append_jsonl,
    human,
    items,
    obj,
    tool_result,
    tool_use,
    write_jsonl,
)


def test_refresh_reads_appended_records_and_restarts_after_truncation(
    tmp_path: Path,
) -> None:
    tree = Tree(tmp_path)
    tree.write_main([human("one", 0)], mtime=0)
    index = make_index(tmp_path, Clock(10))
    index.refresh()

    append_jsonl(tree.main, [human("two", 5)])
    touch(tree.main, 5)
    index.refresh()
    detail = index.agent_detail(SESSION, SESSION)
    assert detail is not None and detail["step_count"] == 2

    tree.write_main([human("fresh", 6)], mtime=6)
    index.refresh()
    detail = index.agent_detail(SESSION, SESSION)
    assert detail is not None
    assert [s["detail"] for s in items(detail["steps"])] == ["fresh"]


def test_new_subagents_appear_only_after_the_whole_pass(tmp_path: Path) -> None:
    goal_sdlc_tree(tmp_path)
    index = make_index(tmp_path, Clock(70))
    tracker = SessionTracker(SESSION, Tree(tmp_path).main)
    seen: list[int] = []

    class SpyLock:
        def __enter__(self) -> None:
            seen.append(len(tracker.subagents))

        def __exit__(self, *_: object) -> None:
            return None

    tracker.refresh(cast(threading.Lock, SpyLock()))
    assert seen == [0, 0] and set(tracker.subagents) == {"c1", "c2"}
    index.refresh()
    detail = index.session_detail(SESSION)
    assert detail is not None and obj(detail["upkeep"])["runs"] == 0


def test_subagent_truncation_keeps_its_meta(tmp_path: Path) -> None:
    tree = Tree(tmp_path)
    tree.write_main([human("go", 0)], mtime=0)
    path = tree.write_subagent(
        "c", [human("a", 0), human("b", 1)], {"agentType": "worker", "finished": True}
    )
    index = make_index(tmp_path, Clock(10))
    index.refresh()
    write_jsonl(path, [human("c", 2)])
    index.refresh()

    detail = index.agent_detail(SESSION, "c")
    assert detail is not None
    assert detail["agent_type"] == "worker" and detail["step_count"] == 1


def test_sessions_outside_the_lookback_are_skipped_and_dropped(tmp_path: Path) -> None:
    old = Tree(tmp_path, "old")
    old.write_main([human("old", 0)], mtime=0)
    new = Tree(tmp_path, "new")
    new.write_main([human("new", 3500)], mtime=3500)
    index = make_index(tmp_path, Clock(3590))
    index.refresh()
    assert [s["id"] for s in items(index.list_sessions()["sessions"])] == ["new", "old"]

    index.clock = Clock(3700)
    index.refresh()
    assert [s["id"] for s in items(index.list_sessions()["sessions"])] == ["new"]


def test_a_transcript_deleted_while_the_folder_is_listed_is_skipped(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    Tree(tmp_path, "gone").write_main([human("gone", 0)], mtime=0)
    Tree(tmp_path).write_main([human("kept", 0)], mtime=0)
    real_stat = Path.stat

    # The listing still names "gone", but the file is deleted before its stat.
    def stat(path: Path, *, follow_symlinks: bool = True) -> os.stat_result:
        if path.stem == "gone":
            raise FileNotFoundError(path)
        return real_stat(path, follow_symlinks=follow_symlinks)

    monkeypatch.setattr(Path, "stat", stat)
    index = make_index(tmp_path, Clock(10))
    index.refresh()
    assert [s["id"] for s in items(index.list_sessions()["sessions"])] == [SESSION]


def test_agent_detail_counts_the_prompts_cut_off_before_its_steps(
    tmp_path: Path,
) -> None:
    tree = Tree(tmp_path)
    records: list[Record] = [human("first", 0), human("second", 0.01)]
    for n in range(STEP_LIMIT):
        records.append(tool_use(f"t{n}", "Bash", {"command": str(n)}, 1 + n / 100))
        records.append(tool_result(f"t{n}", 1 + n / 100))
    records.append(human("third", 6))
    tree.write_main(records, mtime=10)
    index = make_index(tmp_path, Clock(20))
    index.refresh()

    detail = index.agent_detail(SESSION, SESSION)
    assert detail is not None
    assert detail["step_count"] == STEP_LIMIT + 3
    # The two oldest prompts and the oldest command fell out of the window.
    assert detail["prompts_before"] == 2
    assert [obj(s)["kind"] for s in items(detail["steps"])][-1] == "prompt"


def test_unreadable_records_and_step_limit(tmp_path: Path) -> None:
    tree = Tree(tmp_path)
    records: list[Record] = []
    for n in range(STEP_LIMIT + 5):
        records.append(tool_use(f"t{n}", "Bash", {"command": str(n)}, n / 100))
        records.append(tool_result(f"t{n}", n / 100))
    tree.write_main(records, mtime=10)
    with tree.main.open("a", encoding="utf-8") as handle:
        handle.write('{"type":"user", broken\n')
    index = make_index(tmp_path, Clock(20))
    index.refresh()

    detail = index.agent_detail(SESSION, SESSION)
    assert detail is not None
    assert detail["step_count"] == STEP_LIMIT + 5
    assert len(items(detail["steps"])) == STEP_LIMIT
    assert detail["prompts_before"] == 0
    session = index.session_detail(SESSION)
    assert session is not None
    assert obj(session["background"])["unreadable_records"] == 1


def test_background_thread_indexes_and_stops(tmp_path: Path) -> None:
    Tree(tmp_path).write_main([human("x", 0)], mtime=0)
    index = SessionIndex(
        tmp_path,
        timedelta(hours=1),
        resolver=RepoResolver(Runner()),
        clock=Clock(10),
        interval_seconds=0.01,
    )
    index.start()
    index.start()
    deadline = time.monotonic() + 5
    while not index.indexed_once and time.monotonic() < deadline:
        time.sleep(0.01)
    index.stop()

    assert index.indexed_once
    assert len(items(index.list_sessions()["sessions"])) == 1
    index.stop()


def test_stop_interrupts_a_refresh(tmp_path: Path) -> None:
    Tree(tmp_path).write_main([human("x", 0)], mtime=0)
    index = make_index(tmp_path, Clock(10))
    index.stop()
    index.refresh()

    assert not index.indexed_once
    assert index.list_sessions()["sessions"] == []
