from __future__ import annotations

import json
import os
from pathlib import Path
from typing import NoReturn

import pytest

from beehaiive.configfiles.claude_settings import ClaudeSettings, default_claude_home
from beehaiive.configfiles.frontmatter import frontmatter, head
from beehaiive.configfiles.mcp_tab import program
from beehaiive.configfiles.project import inside, memory_folder_name, project_id
from beehaiive.configfiles.registry import ProjectRegistry
from beehaiive.configfiles.sources import ConfigFileError
from beehaiive.configfiles.store import mask_env
from beehaiive.configfiles.walking import cut, walk
from beehaiive.configfiles.workspace import ConfigFiles
from tests.config_fixture import write, write_json

# Front matter


def test_front_matter_reads_flat_and_nested_keys() -> None:
    text = (
        "---\n"
        "name: fact\n"
        "description: 'Has: a colon'\n"
        "metadata:\n"
        "  type: project\n"
        "  # a comment\n"
        'other: "x"\n'
        "---\n"
        "name: not front matter\n"
    )

    assert frontmatter(text) == {
        "name": "fact",
        "description": "Has: a colon",
        "metadata.type": "project",
        "other": "x",
    }


def test_front_matter_joins_block_scalars() -> None:
    text = "---\ndescription: >\n  one\n  two\n\n  three\nname: n\n---\n"

    assert frontmatter(text) == {"description": "one two three", "name": "n"}


def test_a_nested_block_ends_at_its_parent_indent() -> None:
    text = "---\nmetadata:\n  note: |\n    deep\n  type: user\n---\n"

    assert frontmatter(text) == {"metadata.note": "deep", "metadata.type": "user"}


@pytest.mark.parametrize("text", ["", "no front matter", "# Title\n---\nname: x\n"])
def test_text_without_front_matter_has_no_fields(text: str) -> None:
    assert frontmatter(text) == {}


def test_head_reads_the_start_and_survives_a_missing_file(tmp_path: Path) -> None:
    path = write(tmp_path / "a.md", "\ufeff---\nname: a\n---\n" + "x" * 20000)

    assert head(path).startswith("---\nname: a")
    assert len(head(path)) <= 8192
    assert head(tmp_path / "missing.md") == ""


# Where Claude Code keeps its files


def test_claude_settings_follow_the_environment(tmp_path: Path) -> None:
    default = ClaudeSettings.from_values({})
    assert default.home == default_claude_home()
    assert default.state_file == Path.home() / ".claude.json"

    moved = ClaudeSettings.from_values({"CLAUDE_CONFIG_DIR": str(tmp_path)})
    assert moved == ClaudeSettings(tmp_path, tmp_path / ".claude.json")
    ours = ClaudeSettings.from_values(
        {"CLAUDE_CONFIG_DIR": "elsewhere", "BEEHAIIVE_CLAUDE_HOME": str(tmp_path)}
    )
    assert ours.home == tmp_path


def test_memory_folder_names_match_claude_code() -> None:
    assert (
        memory_folder_name("C:\\Users\\me\\My Project.v2")
        == "C--Users-me-My-Project-v2"
    )


def test_inside_compares_whole_folders(tmp_path: Path) -> None:
    assert inside(tmp_path / "a" / "b", tmp_path / "a")
    assert inside(tmp_path / "a", tmp_path / "a")
    assert not inside(tmp_path / "ab", tmp_path / "a")


def test_the_registry_keeps_real_project_folders_only(tmp_path: Path) -> None:
    home = tmp_path / "home"
    real = tmp_path / "work" / "Real"
    real.mkdir(parents=True)
    worktree = tmp_path / "work" / "Real" / ".claude" / "worktrees" / "x"
    worktree.mkdir(parents=True)
    inner = home / ".claude" / "inside"
    inner.mkdir(parents=True)
    state = write_json(
        home / ".claude.json",
        {
            "projects": {
                str(real): {},
                str(real).upper() if os.name == "nt" else str(real): {},
                str(worktree): {},
                str(inner): {},
                str(tmp_path / "missing"): {},
                str(write(tmp_path / "file.txt", "x")): {},
            }
        },
    )
    registry = ProjectRegistry(state, (home / ".claude",))

    projects = registry.projects()

    assert [(p.label, p.root) for p in projects] == [("Real", real.resolve())]
    assert registry.by_id(project_id(real.resolve())) == projects[0]
    assert registry.by_id("0" * 12) is None
    assert memory_folder_name(str(real)) in registry.memory_labels()


def test_the_registry_rereads_a_changed_state_file(tmp_path: Path) -> None:
    first = tmp_path / "First"
    second = tmp_path / "Second"
    first.mkdir()
    second.mkdir()
    state = write_json(tmp_path / "state.json", {"projects": {str(first): {}}})
    registry = ProjectRegistry(state, ())
    assert [p.label for p in registry.projects()] == ["First"]

    write_json(state, {"projects": {str(first): {}, str(second): {}}})
    assert [p.label for p in registry.projects()] == ["First", "Second"]

    state.write_text("not json", encoding="utf-8")
    assert registry.projects() == [] and registry.state() == {}
    state.unlink()
    assert registry.projects() == []


# Sources


def test_a_project_folder_cannot_reach_into_claude_home(tmp_path: Path) -> None:
    home = tmp_path / "home"
    claude = home / ".claude"
    write(claude / "settings.json", "{}")
    write_json(home / ".claude.json", {"projects": {str(home): {}}})
    files = ConfigFiles(ClaudeSettings(claude, home / ".claude.json"), home / ".archon")
    source = f"project:{project_id(home.resolve())}"

    with pytest.raises(ConfigFileError) as refused:
        files.target(source, ".claude/settings.json")

    assert refused.value.status == 404
    assert (
        files.target("user", "settings.json").absolute
        == claude.resolve() / "settings.json"
    )


def test_installed_plugins_read_both_registry_versions(tmp_path: Path) -> None:
    claude = tmp_path / "claude"
    write_json(
        claude / "plugins" / "installed_plugins.json",
        {
            "plugins": {
                "old@m": {"installPath": str(tmp_path / "old"), "version": "1"},
                "new@m": [{"scope": "project", "installPath": str(tmp_path / "new")}],
                "empty@m": [],
            }
        },
    )
    files = ConfigFiles(ClaudeSettings(claude, claude / ".claude.json"), tmp_path / "a")

    plugins = files.installed_plugins()

    assert [(p.id, p.name, p.marketplace, p.version) for p in plugins] == [
        ("new@m", "new", "m", ""),
        ("old@m", "old", "m", "1"),
    ]
    assert files.marketplace_sources() == {}
    assert files.enabled_plugins() == {}


# Small helpers


def test_env_masking_hides_every_value() -> None:
    text = "A=1\nexport B = two words\n# C=3\nD=\nplain\n"

    assert (
        mask_env(text)
        == "A=********\nexport B = ********\n# C=********\nD=\n********\n"
    )


def test_env_masking_hides_a_value_over_several_lines() -> None:
    text = (
        'KEY="-----BEGIN KEY-----\r\nMIIEabc==\r\n-----END KEY-----"\r\n'
        "NEXT=1\r\n"
        "ONE='closed'\r\n"
        'ESCAPED="a\\"\nb"\n'
        "AFTER=2\n"
    )

    assert mask_env(text) == (
        "KEY=********\r\n********\r\n********\r\n"
        "NEXT=********\r\n"
        "ONE=********\r\n"
        "ESCAPED=********\n********\n"
        "AFTER=********\n"
    )


def test_walk_is_bounded_and_skips_tool_folders(tmp_path: Path) -> None:
    for name in ("b.md", "a.md", "deep/c.md", ".git/x", "node_modules/y"):
        write(tmp_path / "root" / name, "x")

    assert walk(tmp_path, "root") == ["root/a.md", "root/b.md", "root/deep/c.md"]
    assert walk(tmp_path, "root", limit=2) == ["root/a.md", "root/b.md"]
    assert walk(tmp_path, "root", name="c.md") == ["root/deep/c.md"]
    assert walk(tmp_path, "missing") == []
    assert cut(["x"] * 2, limit=2) == "Only the first 2 files are listed here."
    assert cut(["x"], limit=2) is None


def test_a_state_file_with_a_project_list_names_none(tmp_path: Path) -> None:
    # The registry's state is plain JSON the MCP tab reads; a list there is ignored.
    state = write_json(tmp_path / "s.json", {"projects": []})
    registry = ProjectRegistry(state, ())

    assert registry.projects() == []
    assert json.loads(state.read_text(encoding="utf-8")) == {"projects": []}


def refuse_disk(*_args: object, **_kwargs: object) -> NoReturn:
    raise AssertionError("program() looked at the disk")


@pytest.mark.parametrize(
    ("command", "name"),
    [
        (r"\\host.example\share\x.exe", "x.exe"),
        (r"C:\Program Files\Srv\srv.exe", "srv.exe"),
        (r"C:\tools\srv.exe --token tok", "srv.exe"),
        ("srv --token tok", "srv"),
        ("  ", ""),
    ],
)
def test_a_server_program_is_read_from_the_text_alone(
    monkeypatch: pytest.MonkeyPatch, command: str, name: str
) -> None:
    # A command from a cloned repository must not make Windows open a share.
    for owner, attribute in (
        (os, "stat"),
        (os.path, "isfile"),
        (os.path, "exists"),
        (Path, "stat"),
        (Path, "is_file"),
        (Path, "exists"),
    ):
        monkeypatch.setattr(owner, attribute, refuse_disk)

    assert program(command) == name
