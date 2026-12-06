from __future__ import annotations

from beehaiive.records import Record, as_dict, as_list
from beehaiive.workflows.checks import check
from beehaiive.workflows.library import workflow_map
from beehaiive.workflows.nodes import Place
from beehaiive.workflows.refs import (
    Ref,
    _as_text,
    node_refs,
    produced,
    readable_path,
    refs_in,
)

NOWHERE = Place(None, None, None, ())


def test_output_references_name_the_node_and_field() -> None:
    text = "$read.output.found and $read.output and $LOOP_PREV.step.output.count"

    assert refs_in(text, "when") == [
        Ref("output", "read", "found", "when"),
        Ref("output", "read", "", "when"),
        Ref("output", "step", "count", "when"),
    ]


def test_input_references_take_either_spelling() -> None:
    assert refs_in('echo "$INPUTS.issue" ${INPUTS_REPO_NAME}', "bash") == [
        Ref("input", "issue", "", "bash"),
        Ref("input", "repo_name", "", "bash"),
    ]


def test_artifact_references_show_their_substitutions() -> None:
    text = 'cat "$ARTIFACTS_DIR/plan-$INPUTS.issue.md" ${ARTIFACTS_DIR}/r/$a.output.id/'

    artifacts = [ref for ref in refs_in(text, "bash") if ref.kind == "artifact"]

    assert artifacts == [
        Ref("artifact", "plan-{issue}.md", "", "bash"),
        Ref("artifact", "r/{a.id}", "", "bash"),
    ]


def test_a_readable_path_shows_outputs_and_inputs() -> None:
    assert readable_path("$x.output/$y.output.f/$INPUTS.n/${INPUTS_M}") == (
        "{x}/{y.f}/{n}/{m}"
    )


def test_a_nodes_reads_are_found_in_its_own_fields_once_each() -> None:
    node: Record = {
        "id": "$skipped.output",
        "depends_on": ["$skipped.output"],
        "when": "$read.output.found == 'true'",
        "bash": "echo $read.output.found $read.output.found",
        "with": {"issue": "$INPUTS.issue"},
        "args": ["$plan.output"],
        "output_format": {"description": "$skipped.output"},
        "loop_group": {"until": "$check.output.done", "nodes": [{"bash": "$m.output"}]},
    }

    assert node_refs(node) == [
        Ref("output", "read", "found", "when"),
        Ref("output", "read", "found", "bash"),
        Ref("input", "issue", "", "with.issue"),
        Ref("output", "plan", "", "args"),
        Ref("output", "check", "done", "loop_group.until"),
    ]


def test_produced_lists_the_declared_fields() -> None:
    node: Record = {
        "output_format": {
            "type": "object",
            "properties": {
                "found": {"type": "boolean", "enum": [True, False]},
                "verdict": {"type": "string", "enum": ["pass", "fail", None]},
                "count": {"type": ["integer", "null"]},
                "odd": "no schema",
            },
            "required": ["found"],
        }
    }

    assert produced(node) == [
        {
            "field": "found",
            "type": "boolean",
            "enum": ["true", "false"],
            "required": True,
        },
        {
            "field": "verdict",
            "type": "string",
            "enum": ["pass", "fail", "null"],
            "required": False,
        },
        {"field": "count", "type": "", "enum": [], "required": False},
        {"field": "odd", "type": "", "enum": [], "required": False},
    ]


def test_a_node_without_declared_fields_produces_nothing() -> None:
    assert produced({}) == []
    assert produced({"output_format": {"type": "string"}}) == []
    assert produced({"output_format": "text"}) == []


def test_as_text_writes_values_the_way_a_condition_compares_them() -> None:
    assert [_as_text(v) for v in (True, False, None, 3, "x")] == [
        "true",
        "false",
        "null",
        "3",
        "x",
    ]


# What check() finds, through the map of a workflow


def checks_of(nodes: list[Record], returns: str = "") -> list[Record]:
    data: Record = {"nodes": nodes, "returns": returns}
    found = as_list(workflow_map(data, (), NOWHERE, None)["checks"])
    return [as_dict(item) or {} for item in found]


VERDICT: Record = {
    "type": "object",
    "properties": {"verdict": {"type": "string", "enum": ["pass", "fail"]}},
}


def test_a_dependency_on_a_missing_node_is_an_error() -> None:
    found = checks_of([{"id": "a", "prompt": "x", "depends_on": ["ghost"]}])

    assert found == [
        {
            "level": "error",
            "node": "a",
            "message": "It depends on ghost, but this workflow has no node ghost.",
        }
    ]


def test_reads_of_missing_nodes_and_undeclared_fields_are_warnings() -> None:
    found = checks_of(
        [
            {"id": "judge", "prompt": "x", "output_format": VERDICT},
            {"id": "use", "bash": "echo $ghost.output $judge.output.score"},
        ],
        returns="judge",
    )

    assert [(f["level"], f["node"]) for f in found] == [
        ("warning", "use"),
        ("warning", "use"),
    ]
    assert found[0]["message"] == (
        "It reads ghost's output, but this workflow has no node ghost."
    )
    assert found[1]["message"] == (
        "It reads judge.score, which judge's output_format does not declare."
    )


def test_a_condition_on_a_value_its_producer_never_gives_is_a_warning() -> None:
    found = checks_of(
        [
            {"id": "judge", "prompt": "x", "output_format": VERDICT},
            {"id": "ok", "prompt": "y", "when": "$judge.output.verdict == 'pass'"},
            {"id": "odd", "prompt": "z", "when": "$judge.output.verdict != 'maybe'"},
        ]
    )

    assert found == [
        {
            "level": "warning",
            "node": "odd",
            "message": "Its condition tests judge.verdict for 'maybe', which judge "
            "never gives (its output_format allows pass, fail).",
        }
    ]


def test_an_output_nobody_reads_is_noted() -> None:
    found = checks_of([{"id": "judge", "prompt": "x", "output_format": VERDICT}])

    assert found == [
        {
            "level": "info",
            "node": "judge",
            "message": "Nothing in this workflow reads judge.verdict.",
        }
    ]


def test_the_returned_node_and_a_whole_output_read_count_as_read() -> None:
    returned = checks_of(
        [{"id": "judge", "prompt": "x", "output_format": VERDICT}], returns="judge"
    )
    whole = checks_of(
        [
            {"id": "judge", "prompt": "x", "output_format": VERDICT},
            {"id": "show", "bash": "echo $judge.output"},
        ]
    )

    assert returned == []
    assert whole == []


def test_a_loops_members_are_checked_too() -> None:
    found = checks_of(
        [
            {
                "id": "repeat",
                "loop_group": {
                    "nodes": [
                        {"id": "inner", "prompt": "x", "output_format": VERDICT},
                        {"id": "next", "prompt": "y", "depends_on": ["inner", "gone"]},
                    ]
                },
            },
            {"id": "after", "bash": "echo $inner.output.verdict"},
        ]
    )

    assert [(f["level"], f["node"]) for f in found] == [("error", "next")]


def test_check_reads_built_nodes_directly() -> None:
    nodes: list[Record] = [
        {"id": "a", "dependsOn": ["b"], "children": [{"id": "b", "dependsOn": []}]}
    ]

    assert check(nodes, "") == []
