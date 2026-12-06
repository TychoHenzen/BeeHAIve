"""A goal-sdlc session that launched a next-ticket stage and a test writer."""

from __future__ import annotations

from pathlib import Path

from tests.session_fixture.tree import Tree
from tests.transcripts import human, text, tool_result, tool_use


def goal_sdlc_tree(root: Path) -> Tree:
    tree = Tree(root)
    tree.write_main(
        [
            human("/goal-sdlc", 0, uuid="p1"),
            tool_use("k1", "Skill", {"skill": "dod-guard:goal-sdlc"}, 1),
            tool_result("k1", 2),
            tool_use("a1", "Agent", {"description": "next-ticket 405"}, 3),
            tool_result("a1", 4, result={"status": "async_launched", "agentId": "c1"}),
            {"type": "custom-title", "customTitle": "Goal run"},
        ],
        mtime=4,
    )
    tree.write_subagent(
        "c1",
        [
            human("Skill: dod-guard:next-ticket 405\nImplement it.", 4),
            tool_use("a2", "Agent", {"description": "Write the tests"}, 10),
            tool_result("a2", 50),
            tool_use("t1", "Bash", {"command": "pytest"}, 60),
            {
                "type": "pr-link",
                "prNumber": 12,
                "prUrl": "https://github.com/o/r/pull/12",
                "prRepository": "o/r",
            },
        ],
        {
            "agentType": "stage-standard",
            "description": "next-ticket 405",
            "toolUseId": "a1",
        },
    )
    tree.write_subagent(
        "c2",
        [human("Write the tests for #405", 10), text("Tests written for #405", 49)],
        {"agentType": "tdd", "description": "Write the tests", "toolUseId": "a2"},
    )
    return tree
