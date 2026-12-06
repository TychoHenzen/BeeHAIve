from __future__ import annotations

from beehaiive.records import as_dict, as_list, dig
from beehaiive.workflows.spans import Note, Span, parse

FLOW = """\
name: flow
description: A sample.
nodes:
  # Reads the issue.
  #
  # Second paragraph.
  - id: read
    # The script prints JSON.
    bash: |
      # not a comment, shell text
      - id: not-a-node
      echo done
    timeout: 60

  # Decides.
  - id: decide
    prompt: >-
      Decide # with a hash
    # Only when read found one.
    when: "$read.output.found == 'true'"
    # Trailing remark about decide.
  - id: last
    command: assess
"""

LOOP = """\
name: loop
nodes:
  # Repeats until done.
  - id: repeat
    # The group's settings.
    loop_group:
      max_iterations: 3
      nodes:
        # First member.
        - id: one
          # Runs the step.
          bash: echo one
        # Second member.
        - id: two
          prompt: next
  - id: after
    depends_on: [repeat]
    prompt: done
"""


def node(parsed_data: object, at: int) -> object:
    return as_list(dig(parsed_data, "nodes"))[at]


def test_block_scalars_are_values_not_yaml() -> None:
    parsed = parse(FLOW)

    assert parsed.error is None
    read = as_dict(node(parsed.data, 0)) or {}
    decide = as_dict(node(parsed.data, 1)) or {}
    assert read["bash"] == (
        "# not a comment, shell text\n- id: not-a-node\necho done\n"
    )
    assert decide["prompt"] == "Decide # with a hash"
    # The shell's "#" line is no note, and its "- id:" line no node.
    assert parsed.spans[0].notes == (Note("bash", "The script prints JSON."),)
    assert len(parsed.spans) == 3


def test_the_comment_above_a_node_is_its_why() -> None:
    spans = parse(FLOW).spans

    # Comment lines join, and a bare "#" starts a new paragraph.
    assert spans[0].why == "Reads the issue.\n\nSecond paragraph."
    assert spans[1].why == "Decides."
    assert spans[2].why == ""


def test_comments_inside_a_node_are_notes_on_the_key_below() -> None:
    spans = parse(FLOW).spans

    assert spans[1].notes == (
        Note("when", "Only when read found one."),
        # Nothing of its own follows the last comment, so it names no key.
        Note("", "Trailing remark about decide."),
    )


def test_each_node_gets_its_line_span() -> None:
    spans = parse(FLOW).spans

    # The blank line and the comment above "decide" are not read's own lines.
    assert [(s.first, s.start, s.end) for s in spans] == [
        (4, 7, 13),
        (15, 16, 21),
        (22, 22, 23),
    ]


def test_no_comment_belongs_to_two_nodes() -> None:
    spans = parse(FLOW).spans

    for before, after in zip(spans, spans[1:], strict=False):
        assert before.end < after.first
    # A comment indented to decide's keys stays decide's, not last's why.
    assert spans[2].first == spans[2].start


def test_a_loops_member_nodes_are_parsed() -> None:
    parsed = parse(LOOP)

    repeat, after = parsed.spans
    assert (repeat.first, repeat.start, repeat.end) == (3, 4, 15)
    assert repeat.why == "Repeats until done."
    assert repeat.children == (
        Span(9, 10, 12, "First member.", (Note("bash", "Runs the step."),), ()),
        Span(13, 14, 15, "Second member.", (), ()),
    )
    assert (after.first, after.start, after.end) == (16, 16, 18)


def test_a_members_comments_are_not_the_groups_notes() -> None:
    repeat = parse(LOOP).spans[0]

    assert repeat.notes == (Note("loop_group", "The group's settings."),)


def test_a_node_that_opens_with_a_block_scalar_is_read() -> None:
    text = (
        "nodes:\n"
        "  - bash: |\n"
        "      # shell comment\n"
        "      echo\n"
        "    # The id comes last.\n"
        "    id: first\n"
    )

    parsed = parse(text)

    assert dig(node(parsed.data, 0), "id") == "first"
    assert parsed.spans[0].notes == (Note("id", "The id comes last."),)
    assert (parsed.spans[0].start, parsed.spans[0].end) == (2, 6)


def test_a_node_that_is_no_mapping_still_gets_its_lines() -> None:
    parsed = parse("nodes:\n  # A bare value.\n  - just text\n")

    assert parsed.spans == (Span(2, 3, 3, "A bare value.", (), ()),)


def test_a_yaml_syntax_error_is_a_problem_not_an_exception() -> None:
    parsed = parse("name: x\nnodes: [\n  - id: a\n")

    assert parsed.data is None
    assert parsed.spans == ()
    assert parsed.error is not None
    assert parsed.error.startswith("The file is not valid YAML on line ")


def test_a_character_yaml_cannot_read_is_a_problem() -> None:
    parsed = parse("name: \x01\n")

    assert (parsed.data, parsed.error) == (None, "The file is not valid YAML.")


def test_a_file_that_is_no_mapping_is_a_problem() -> None:
    for text in ("- a\n- b\n", "", "just text\n"):
        parsed = parse(text)

        assert parsed.data is None
        assert parsed.error == "The file does not hold a YAML mapping."


def test_a_file_without_a_node_list_has_no_spans() -> None:
    assert parse("name: x\n").spans == ()
    assert parse("name: x\nnodes:\n  a: 1\n").spans == ()
    assert parse("name: x\nnodes:\n  a: 1\n").error is None
