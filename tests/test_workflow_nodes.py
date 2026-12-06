from __future__ import annotations

from pathlib import Path

from beehaiive.records import Record, as_dict, as_list, dig
from beehaiive.workflows.nodes import Place, build_node
from beehaiive.workflows.scripts import ScriptReader
from beehaiive.workflows.spans import parse

NOWHERE = Place(None, None, None, ())


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, "utf-8")
    return path


def bare(node: Record) -> Record:
    return build_node(node, None, NOWHERE, None)


# What each kind of node does


def test_each_kind_says_what_it_does_without_files() -> None:
    cases: list[tuple[Record, str, Record]] = [
        (
            {"bash": "# setup\nset -euo pipefail\n\necho hi\n"},
            "bash",
            {"kind": "shell", "summary": "echo hi"},
        ),
        ({"bash": "# only a comment\n"}, "bash", {"kind": "shell", "summary": ""}),
        (
            {"script": "const x = 1;\n", "runtime": "bun"},
            "script",
            {"kind": "inline", "runtime": "bun", "summary": "const x = 1;"},
        ),
        (
            {"prompt": "\nDecide now.\nMore."},
            "prompt",
            {"kind": "prompt", "summary": "Decide now."},
        ),
        (
            {"include": "pbi-check"},
            "include",
            {"kind": "include", "workflow": "pbi-check"},
        ),
        (
            {"approval": {"message": "Ship it?"}},
            "approval",
            {"kind": "approval", "summary": "{message: Ship it?}"},
        ),
        ({"cancel": "Done."}, "cancel", {"kind": "cancel", "summary": "Done."}),
        ({"wait": None}, "wait", {"kind": "wait", "summary": ""}),
        ({"loop": {"max": 2}}, "loop", {"kind": "loop", "summary": "{max: 2}"}),
        ({"mystery": 1}, "unknown", {"kind": "unknown", "summary": ""}),
        # Archon serves a copy with no file, so a command is not missing.
        (
            {"command": "assess"},
            "command",
            {"kind": "command", "name": "assess", "missing": False},
        ),
    ]

    for raw, kind, what in cases:
        built = bare({"id": "n", **raw})
        assert (built["kind"], built["what"]) == (kind, what)
        assert built["body"] == (
            raw.get(kind) if kind in ("bash", "script", "prompt") else ""
        )


def test_a_node_lists_its_wiring() -> None:
    built = bare(
        {
            "id": "use",
            "depends_on": ["read"],
            "when": "$read.output.found == 'true'",
            "trigger_rule": "all_success",
            "prompt": "Use $read.output.text",
        }
    )

    assert (built["id"], built["dependsOn"], built["triggerRule"]) == (
        "use",
        ["read"],
        "all_success",
    )
    assert built["when"] == "$read.output.found == 'true'"
    assert [dig(r, "where") for r in as_list(built["reads"])] == ["when", "prompt"]
    assert (built["why"], built["notes"], built["lines"], built["source"]) == (
        "",
        [],
        None,
        "",
    )
    assert (built["include"], built["loop"], built["children"]) == (None, None, [])


def test_settings_show_every_other_key_on_one_line() -> None:
    built = bare(
        {
            "id": "s",
            "prompt": "x",
            "with": {"skipped": 1},
            "model": "opus",
            "retry": {"max": 2, "on": ["fail"]},
            "fresh": True,
            "quiet": False,
            "empty": [],
            "nothing": None,
            "long": "y" * 200,
        }
    )

    assert built["settings"] == [
        ["model", "opus"],
        ["retry", "{max: 2, on: [fail]}"],
        ["fresh", "true"],
        ["quiet", "false"],
        ["empty", "[]"],
        ["nothing", "null"],
        ["long", "y" * 157 + "..."],
    ]


def test_an_include_lists_what_it_hands_over() -> None:
    built = bare(
        {"id": "i", "include": "pbi-check", "with": {"issue": 7, "flags": [1, 2]}}
    )

    assert built["include"] == {
        "workflow": "pbi-check",
        "with": {"issue": "7", "flags": "[1, 2]"},
    }


# Nodes read from a pack on disk

GATE = """\
// Decides whether the loop is done.
export function done() {
  return true;
}

export function launch() {
  run(["workflow", "run", "child"]);
}

runCli({
  commands: {
    done,
    launch,
  },
});
"""

FLOW = """\
nodes:
  # Builds until the gate says done.
  - id: repeat
    loop_group:
      until_bash: node "$PACK_DIR/scripts/gate.mjs" done
      max_iterations: 4
      on_exhausted: fail
      fresh_context: true
      nodes:
        # Runs the gate's launch.
        - id: start
          bash: |
            node "$PACK_DIR/scripts/gate.mjs" launch
            archon workflow run other
        - id: judge
          # Its own prompt file.
          command: assess
"""


def pack_place(tmp_path: Path) -> tuple[Place, ScriptReader]:
    root = tmp_path / "workflows"
    pack = root / "dod"
    write(pack / "scripts" / "gate.mjs", GATE)
    file = write(pack / "build" / "build.yaml", FLOW)
    write(pack / "build" / "commands" / "assess.md", "# Assess\n\nReads the PR.\n")
    place = Place(file, pack, root, tuple(FLOW.splitlines()))
    return place, ScriptReader(root)


def test_a_loop_group_carries_its_gate_and_members(tmp_path: Path) -> None:
    place, scripts = pack_place(tmp_path)
    parsed = parse(FLOW)
    raw = as_dict(as_list(dig(parsed.data, "nodes"))[0]) or {}

    built = build_node(raw, parsed.spans[0], place, scripts)

    assert (built["kind"], built["why"], built["lines"]) == (
        "loop_group",
        "Builds until the gate says done.",
        [2, 3, 17],
    )
    assert built["loop"] == {
        "until": 'node "$PACK_DIR/scripts/gate.mjs" done',
        "untilDoc": "Decides whether the loop is done.",
        "untilFile": "dod/scripts/gate.mjs",
        "untilCommand": "done",
        "max": 4,
        "onExhausted": "fail",
        "freshContext": True,
    }
    start, judge = (as_dict(c) or {} for c in as_list(built["children"]))
    assert (start["why"], start["lines"]) == ("Runs the gate's launch.", [10, 11, 14])
    assert str(start["source"]).startswith("        # Runs the gate's launch.\n")
    # The script's own start and the shell's are both listed.
    assert start["starts"] == ["child", "other"]
    assert dig(start, "what", "kind") == "script"
    assert dig(start, "what", "function") == "launch"
    assert dig(start, "what", "starts") == ["child"]
    assert judge["notes"] == [{"key": "command", "text": "Its own prompt file."}]
    assert dig(judge, "what", "file") == "dod/build/commands/assess.md"
    assert dig(judge, "what", "title") == "Assess"
    assert dig(judge, "what", "missing") is False


def test_a_node_that_runs_two_scripts_counts_both(tmp_path: Path) -> None:
    place, scripts = pack_place(tmp_path)
    shell = (
        'node "$PACK_DIR/scripts/gate.mjs" done\n'
        'node "$PACK_DIR/scripts/gate.mjs" launch\n'
    )

    built = build_node({"id": "two", "bash": shell}, None, place, scripts)

    # The first script says what the node does; the second still starts child.
    assert dig(built, "what", "function") == "done"
    assert dig(built, "what", "starts") == ["child"]
    assert built["starts"] == ["child"]
    assert dig(built, "what", "others") == [
        {
            "file": "dod/scripts/gate.mjs",
            "command": "launch",
            "function": "launch",
            "doc": "",
        }
    ]


def test_a_command_with_no_prompt_file_is_missing(tmp_path: Path) -> None:
    place, scripts = pack_place(tmp_path)

    built = build_node({"id": "x", "command": "nowhere"}, None, place, scripts)

    assert built["what"] == {"kind": "command", "name": "nowhere", "missing": True}


def test_a_loop_without_a_script_gate_shows_only_its_text() -> None:
    built = bare({"id": "l", "loop_group": {"until": "$check.output.done"}})

    assert dig(built, "loop", "until") == "$check.output.done"
    assert dig(built, "loop", "untilDoc") == ""
    assert dig(built, "loop", "untilFile") == ""
