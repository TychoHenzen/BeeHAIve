"""Sessions outside the lookback, opened by id (an old run's agent step)."""

from __future__ import annotations

from pathlib import Path

from beehaiive.sessions import ARCHIVE_KEEP
from tests.session_fixture import Clock, Runner, Tree, make_index
from tests.transcripts import human

OLD = "0123abcd-0000-4000-8000-00000000000a"


def test_a_session_outside_the_lookback_opens_by_id_without_being_listed(
    tmp_path: Path,
) -> None:
    tree = Tree(tmp_path, OLD)
    tree.write_main([human("old", 0)], mtime=0)
    tree.write_subagent("c", [human("c", 1)])
    runner = Runner()
    index = make_index(tmp_path, Clock(7200), runner)
    index.refresh()

    detail = index.session_detail(OLD)
    assert detail is not None and detail["id"] == OLD
    agent = index.agent_detail(OLD, "c")
    assert agent is not None and agent["step_count"] == 1
    assert index.agent_detail(OLD, "gone") is None
    assert index.list_sessions()["sessions"] == []
    # Opening an old session reads the transcript only; it never runs git or gh.
    assert runner.calls == []


def test_only_a_session_id_shaped_name_is_looked_up_on_disk(tmp_path: Path) -> None:
    Tree(tmp_path, "old").write_main([human("old", 0)], mtime=0)
    index = make_index(tmp_path, Clock(7200))
    index.refresh()
    assert index.session_detail("old") is None
    assert index.session_detail("*") is None
    assert index.session_detail("0123abcd-0000-4000-8000-0000000000ff") is None


def test_opened_old_sessions_are_kept_only_up_to_the_limit(tmp_path: Path) -> None:
    ids = [f"0123abcd-0000-4000-8000-{n:012x}" for n in range(ARCHIVE_KEEP + 1)]
    for session in ids:
        Tree(tmp_path, session).write_main([human(session, 0)], mtime=0)
    index = make_index(tmp_path, Clock(7200))
    for session in ids:
        assert index.session_detail(session) is not None
    assert list(index._archived) == ids[1:]
    # Opening one again makes it the most recent, so the next eviction skips it.
    index.session_detail(ids[1])
    assert list(index._archived)[-1] == ids[1]
