"""What the session index shows: titles, links, statuses and details."""

from __future__ import annotations

from pathlib import Path

from tests.session_fixture import SESSION, Clock, Runner, Tree, make_index
from tests.session_fixture.goal_sdlc import goal_sdlc_tree
from tests.transcripts import (
    human,
    items,
    notification,
    obj,
    tool_result,
    tool_use,
)


def test_goal_sdlc_session_links_stage_issue_project_and_subagents(
    tmp_path: Path,
) -> None:
    goal_sdlc_tree(tmp_path)
    index = make_index(tmp_path, Clock(70))

    assert index.list_sessions() == {"indexing": True, "sessions": []}
    index.refresh()
    listing = index.list_sessions()
    assert listing["indexing"] is False
    (summary,) = items(listing["sessions"])

    assert summary["title"] == "Goal run"
    assert summary["workflow"] == "goal-sdlc"
    assert summary["status"] == "working"
    assert summary["repository"] == {"name": "o/r", "url": "https://github.com/o/r"}
    assert summary["projects"] == [
        {"number": 10, "title": "R", "url": "https://github.com/users/o/projects/10"}
    ]
    assert items(summary["pull_requests"])[0]["number"] == 12
    (stage,) = items(obj(summary["now"])["stages"])
    assert stage["stage"] == "next-ticket" and stage["issue"] == 405
    assert stage["issue_url"] == "https://github.com/o/r/issues/405"
    assert stage["agent_id"] == "c1" and stage["outcome"] == "running"
    (live,) = items(summary["live"])
    assert live["agent_id"] == "c1" and live["doing"] == "Bash: pytest"
    assert summary["attention_count"] == 0

    detail = index.session_detail(SESSION)
    assert detail is not None
    (row,) = items(detail["issues"])
    assert row["issue"] == 405 and row["outcome"] == "running"
    assert [c["agent_id"] for c in items(row["stages"])] == ["c1"]
    assert obj(detail["upkeep"])["runs"] == 0
    assert "turns" not in detail


def test_agent_detail_has_result_children_and_steps(tmp_path: Path) -> None:
    goal_sdlc_tree(tmp_path)
    index = make_index(tmp_path, Clock(70))
    index.refresh()

    root = index.agent_detail(SESSION, SESSION)
    assert root is not None
    assert root["stage"] is None and root["outcome"] is None
    launch = next(s for s in items(root["steps"]) if s["id"] == "a1")
    assert launch["child_agent_id"] == "c1" and launch["status"] == "running"
    stage = index.agent_detail(SESSION, "c1")
    assert stage is not None
    assert stage["stage"] == "next-ticket" and stage["outcome"] == "running"
    assert stage["agent_type"] == "stage-standard"
    (child,) = items(stage["children"])
    assert child["agent_id"] == "c2" and child["outcome"] == "done"
    assert child["note"] == "Tests written for #405"
    leaf = index.agent_detail(SESSION, "c2")
    assert leaf is not None
    assert leaf["result"] == "Tests written for #405"
    assert leaf["problem_counts"] == {} and leaf["children"] == []
    assert index.agent_detail(SESSION, "missing") is None
    assert index.agent_detail("missing", SESSION) is None
    assert index.session_detail("missing") is None


def test_projects_are_fetched_only_for_goal_sdlc_sessions(tmp_path: Path) -> None:
    tree = Tree(tmp_path)
    tree.write_main(
        [human("hi", 0), tool_use("t1", "Bash", {"command": "ls"}, 1)], mtime=1
    )
    runner = Runner()
    index = make_index(tmp_path, Clock(10), runner)
    index.refresh()
    index.refresh()

    (summary,) = items(index.list_sessions()["sessions"])
    assert summary["workflow"] is None and summary["projects"] == []
    assert runner.calls == ["git"]
    detail = index.session_detail(SESSION)
    assert detail is not None
    assert "issues" not in detail
    (turn,) = items(detail["turns"])
    assert turn["request"] == "hi" and turn["running"] is True


def test_statuses_follow_notifications_and_time(tmp_path: Path) -> None:
    tree = Tree(tmp_path)
    tree.write_main(
        [
            tool_use("a1", "Agent", {"description": "done one"}, 0),
            tool_result("a1", 1, result={"status": "async_launched"}),
            tool_use("a2", "Agent", {"description": "failed one"}, 0),
            tool_result("a2", 1, result={"status": "async_launched"}),
            tool_use("a3", "Agent", {"description": "silent one"}, 0),
            tool_result("a3", 1, result={"status": "async_launched"}),
            notification("a1", 100, "completed"),
            notification("a2", 100, "failed", "crashed"),
        ],
        mtime=100,
    )
    for agent_id, tool_id in (("d", "a1"), ("f", "a2"), ("s", "a3")):
        tree.write_subagent(agent_id, [human("go", 1)], {"toolUseId": tool_id})
    tree.write_subagent("m", [human("go", 1)], {"finished": True})
    tree.write_subagent("o", [human("go", 1)], {"toolUseId": "unknown"})
    index = make_index(tmp_path, Clock(1000))
    index.refresh()

    status: dict[str, object] = {}
    for agent_id in (SESSION, "d", "f", "s", "m", "o"):
        agent = index.agent_detail(SESSION, agent_id)
        assert agent is not None
        status[agent_id] = agent["status"]
    assert status == {
        SESSION: "idle",
        "d": "finished",
        "f": "failed",
        "s": "stalled",
        "m": "finished",
        "o": "stalled",
    }
    detail = index.session_detail(SESSION)
    assert detail is not None
    attention = {a["agent_id"]: a["kind"] for a in items(detail["attention"])}
    assert attention == {"f": "failed", "s": "stalled", "o": "stalled"}
    failed = next(a for a in items(detail["attention"]) if a["agent_id"] == "f")
    assert failed["note"] == "crashed"


def test_a_long_running_tool_keeps_an_agent_working(tmp_path: Path) -> None:
    tree = Tree(tmp_path)
    tree.write_main([tool_use("t1", "Bash", {"command": "make"}, 0)], mtime=0)
    index = make_index(tmp_path, Clock(14 * 60))
    index.refresh()
    (summary,) = items(index.list_sessions()["sessions"])
    assert summary["status"] == "working"

    index.clock = Clock(16 * 60)
    (summary,) = items(index.list_sessions()["sessions"])
    assert summary["status"] == "idle"


def test_working_sessions_sort_first(tmp_path: Path) -> None:
    # "busy" is older but still inside a long tool call; "recent" has gone quiet.
    busy = [tool_use("t1", "Bash", {"command": "make"}, 3000)]
    Tree(tmp_path, "busy").write_main(busy, mtime=3000)
    Tree(tmp_path, "recent").write_main([human("x", 3400)], mtime=3400)
    index = make_index(tmp_path, Clock(3550))
    index.refresh()

    sessions = items(index.list_sessions()["sessions"])
    assert [(s["id"], s["status"]) for s in sessions] == [
        ("busy", "working"),
        ("recent", "idle"),
    ]


def test_titles_fall_back_to_folder_then_id(tmp_path: Path) -> None:
    Tree(tmp_path, "with-cwd").write_main([human("x", 0)], mtime=0)
    Tree(tmp_path, "no-cwd").write_main([{"type": "user", "message": {}}], mtime=0)
    index = make_index(tmp_path, Clock(10))
    index.refresh()

    titles = {s["id"]: s["title"] for s in items(index.list_sessions()["sessions"])}
    assert titles == {"with-cwd": "repo", "no-cwd": "no-cwd"}
