"""The Markdown prompt a command node names, and what its heading says."""

from __future__ import annotations

from pathlib import Path

from beehaiive.workflows.commands import _MAX_BYTES, _heading, find_command


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, "utf-8")
    return path


def test_a_command_is_read_from_the_workflows_own_folder_first(tmp_path: Path) -> None:
    root = tmp_path / "workflows"
    pack = root / "dod"
    file = pack / "build" / "build.yaml"
    write(pack / "build" / "commands" / "assess.md", "# Own\n\nThe build's.\n")
    write(pack / "commands" / "assess.md", "# Pack\n\nThe pack's.\n")
    write(pack / "commands" / "shared.md", "# Shared\n\nFor all.\n")

    own = find_command("assess", file, pack, root)
    shared = find_command("shared", file, pack, root)

    assert own is not None
    assert (own.name, own.file, own.title, own.summary) == (
        "assess",
        "dod/build/commands/assess.md",
        "Own",
        "The build's.",
    )
    assert own.text == "# Own\n\nThe build's.\n"
    assert shared is not None and shared.file == "dod/commands/shared.md"


def test_an_unreadable_command_file_is_passed_over(tmp_path: Path) -> None:
    root = tmp_path / "workflows"
    pack = root / "dod"
    file = pack / "build" / "build.yaml"
    write(pack / "build" / "commands" / "big.md", "x" * (_MAX_BYTES + 1))
    write(pack / "commands" / "big.md", "# Small\n")
    (pack / "build" / "commands" / "bad.md").write_bytes(b"\xff\xfe\x00")

    big = find_command("big", file, pack, root)

    assert big is not None and big.file == "dod/commands/big.md"
    assert find_command("bad", file, pack, root) is None
    assert find_command("absent", file, pack, root) is None


def test_a_command_name_that_could_leave_its_folder_is_refused(tmp_path: Path) -> None:
    root = tmp_path / "workflows"
    # "../../secret" from the pack's commands folder would name this file.
    write(root / "secret.md", "# Secret\n")
    file = root / "dod" / "build" / "build.yaml"

    for name in ("../../secret", "a/b", "", ".hidden"):
        assert find_command(name, file, root / "dod", root) is None


def test_a_prompts_title_and_summary_follow_its_front_matter() -> None:
    text = "---\ndescription: x\n---\n\n# Assess the PR\n\nReads it\nclosely.\n\n"

    assert _heading(text + "More.\n") == ("Assess the PR", "Reads it closely.")


def test_a_summary_is_only_the_paragraph_right_after_the_title() -> None:
    # A heading never joins the summary, even one right under the title.
    assert _heading("# T\n\n## Inputs\n\nbody\n") == ("T", "")
    assert _heading("# T\npara\n## X\nmore\n") == ("T", "para")
    assert _heading("Just text.\n\n# Late\n") == ("", "Just text.")
    # Front matter that never closes skips only its opening fence.
    assert _heading("---\n# T\n\nBody.\n") == ("T", "Body.")
    assert _heading("") == ("", "")
