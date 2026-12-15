from __future__ import annotations

import codecs
import json
import os
import stat
import sys
from pathlib import Path

import pytest

from beehaiive.configfiles import archon_tab, skills_tab, store, walking
from beehaiive.configfiles.entries import pinned
from beehaiive.configfiles.sources import USER_RULES, Source
from tests.archon_fakes import ACTION
from tests.config_fixture import config_setup, group, titles, write, write_json

# The tabs


def test_instructions_list_your_files_and_each_project(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)

    listing = setup.tab("instructions")

    mine = group(listing, "Every project")
    assert titles(mine["entries"]) == ["CLAUDE.md", "style.md"]
    assert mine["entries"][1]["description"] == "House style"
    assert mine["create"] == {
        "source": "user",
        "dir": "rules",
        "kind": "rule",
        "label": "New rule",
    }
    demo = group(listing, "Demo")
    assert [e["path"] for e in demo["entries"]] == ["CLAUDE.md"]
    assert demo["entries"][0]["source"] == setup.project_source


def test_memory_groups_by_project_and_flags_index_gaps(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)

    demo = group(setup.tab("memory"), "Demo")

    assert demo["detail"] == str(setup.project)
    assert titles(demo["entries"]) == ["MEMORY.md", "fact", "stray"]
    assert demo["entries"][1]["badges"] == ["project"]
    assert demo["entries"][2]["badges"] == ["feedback", "not in MEMORY.md"]
    assert demo["warning"] == "MEMORY.md links to files that are gone: gone.md"
    assert demo["create"]["dir"] == setup.memory


def test_a_long_memory_index_still_lists_its_last_memories(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)
    filler = "".join(f"- A note about topic {n:03} that runs on.\n" for n in range(300))
    index = "- [Fact](fact.md)\n" + filler + "- [Stray](stray.md)\n"
    assert len(index) > 8192
    write(setup.claude / setup.memory / "MEMORY.md", index)

    demo = group(setup.tab("memory"), "Demo")

    assert demo["entries"][2]["badges"] == ["feedback"]
    assert demo["warning"] is None


def test_a_memory_folder_with_no_index_flags_every_memory(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)
    (setup.claude / setup.memory / "MEMORY.md").unlink()

    demo = group(setup.tab("memory"), "Demo")

    assert titles(demo["entries"]) == ["fact", "stray"]
    assert demo["entries"][0]["badges"] == ["project", "not in MEMORY.md"]
    assert demo["entries"][1]["badges"] == ["feedback", "not in MEMORY.md"]
    assert demo["warning"] is None


def test_skills_cover_yours_synced_projects_and_enabled_plugins(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)

    listing = setup.tab("skills")

    quiet = group(listing, "Your skills")["entries"][0]
    assert quiet["title"] == "quiet" and quiet["badges"] == ["off"]
    assert titles(quiet["children"]) == ["scripts/run.py"]
    synced = group(listing, "Synced from claude.ai")["entries"]
    assert titles(synced) == ["doc"] and synced[0]["editable"] is False
    assert titles(group(listing, "Demo")["entries"]) == ["pskill"]
    assert titles(group(listing, "Plugin tool")["entries"]) == ["tool:lint"]
    assert all(g["title"] != "Plugin idle" for g in listing["groups"])
    assert "old" not in json.dumps(listing)


def test_a_plugin_skill_is_never_marked_off(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)
    settings = setup.claude / "settings.json"
    data = json.loads(settings.read_text(encoding="utf-8"))
    # skillOverrides does not reach plugin skills, by either name.
    data["skillOverrides"].update({"lint": "off", "tool:lint": "off"})
    write_json(settings, data)

    listing = setup.tab("skills")

    lint = group(listing, "Plugin tool")["entries"][0]
    assert lint["title"] == "tool:lint" and lint["badges"] == []
    assert group(listing, "Your skills")["entries"][0]["badges"] == ["off"]


def test_a_leftover_sync_copy_is_not_listed_as_a_skill(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)
    staged = setup.claude / "skills" / "synced" / "abc" / ".staging" / "9" / "doc"
    write(staged / "SKILL.md", "---\nname: doc\n---\n")

    synced = group(setup.tab("skills"), "Synced from claude.ai")["entries"]

    assert titles(synced) == ["doc"]
    assert synced[0]["path"] == "skills/synced/abc/doc/SKILL.md"


def test_a_skill_with_many_files_hides_no_other_skill(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)
    big = setup.claude / "skills" / "big"
    write(big / "SKILL.md", "---\nname: big\n---\n")
    for number in range(walking.WALK_LIMIT + 5):
        write(big / "schemas" / f"part{number:03}.xsd", "<x/>")
    write(setup.claude / "skills" / "zzz" / "SKILL.md", "---\nname: zzz\n---\n")

    mine = group(setup.tab("skills"), "Your skills")["entries"]

    assert titles(mine) == ["big", "quiet", "zzz"]
    assert len(mine[0]["children"]) == skills_tab.SKILL_FILES


def test_agents_and_commands(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)

    listing = setup.tab("agents")

    assert titles(group(listing, "Your agents")["entries"]) == ["helper"]
    commands = group(listing, "Your slash commands")
    assert titles(commands["entries"]) == ["deploy/ship.md"]
    assert commands["warning"] is None
    assert titles(group(listing, "Demo")["entries"]) == [".claude/agents/pa.md"]


def test_settings_and_archon_tabs(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)

    settings = setup.tab("settings")
    assert titles(group(settings, "Every project")["entries"]) == ["settings.json"]
    assert titles(group(settings, "Demo")["entries"]) == [".claude/settings.json"]
    assert len(settings["notes"]) == 2

    archon = setup.tab("archon")
    assert titles(group(archon, "Archon home")["entries"]) == ["config.yaml", ".env"]
    assert titles(group(archon, "Workflows dod-guard/flow-a")["entries"]) == [
        "flow.yaml"
    ]
    assert titles(group(archon, "Workflows")["entries"]) == ["workflows/top.yaml"]
    assert titles(group(archon, "Demo")["entries"]) == [".archon/workflows/flow.yaml"]
    assert "archon.db" not in json.dumps(archon)
    assert any("Archon's live install" in note for note in archon["notes"])


def test_the_archon_tab_lists_every_workflow_file(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)
    count = walking.WALK_LIMIT + 50
    for number in range(count):
        write(setup.archon / "workflows" / "big" / f"w{number:04}.yaml", "name: w\n")

    listing = setup.tab("archon")

    assert len(group(listing, "Workflows big")["entries"]) == count
    assert not any("Only the first" in note for note in listing["notes"])


def test_the_archon_tab_says_when_it_stops_listing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = config_setup(tmp_path)
    monkeypatch.setattr(archon_tab, "WORKFLOW_LIMIT", 3)
    for number in range(5):
        write(setup.archon / "workflows" / "big" / f"w{number}.yaml", "name: w\n")

    notes = setup.tab("archon")["notes"]

    assert any("Only the first 3 files" in note for note in notes)


def test_hooks_show_a_script_that_windows_policy_runs(tmp_path: Path) -> None:
    policy: dict[str, object] = {
        "hooks": {
            "PostToolBatch": [
                {
                    "hooks": [
                        {
                            "type": "command",
                            "command": "python",
                            "args": ["-B", "C:/Users/x/.claude/hooks/pace_gate.py"],
                            "timeout": 600,
                        }
                    ]
                }
            ]
        }
    }
    setup = config_setup(tmp_path, policy=lambda: policy)
    write(setup.claude / "hooks" / "pace_gate.py", "pass\n")

    listing = setup.tab("hooks")

    registered = group(listing, "Windows policy")
    assert titles(registered["entries"]) == ["PostToolBatch"]
    assert registered["entries"][0]["description"] == (
        "python -B C:/Users/x/.claude/hooks/pace_gate.py"
    )
    assert registered["entries"][0]["source"] is None
    scripts = group(listing, "Hook scripts")["entries"]
    assert ("pace_gate.py", ["run on PostToolBatch"]) in [
        (s["title"], s["badges"]) for s in scripts
    ]


def test_hooks_without_a_policy_have_no_policy_group(tmp_path: Path) -> None:
    listing = config_setup(tmp_path).tab("hooks")

    assert all(g["title"] != "Windows policy" for g in listing["groups"])


def test_hooks_list_each_command_and_the_scripts(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)
    # "rd.py" sits inside "guard.py" but no hook runs it.
    write(setup.claude / "hooks" / "rd.py", "pass\n")

    listing = setup.tab("hooks")

    mine = group(listing, "Your settings")["entries"]
    assert titles(mine) == ["PreToolUse - Bash", "SessionStart"]
    assert mine[0]["badges"] == ["command", "timeout 5s"]
    assert mine[0]["find"] == "python ~/.claude/hooks/guard.py"
    assert titles(group(listing, "Plugin tool")["entries"]) == ["Stop"]
    scripts = group(listing, "Hook scripts")["entries"]
    assert [(s["title"], s["badges"]) for s in scripts] == [
        ("guard.py", ["run on PreToolUse"]),
        ("rd.py", []),
    ]
    # Demo's settings declare no hooks, and an empty group is left out.
    assert all(g["title"] != "Demo" for g in listing["groups"])


def test_plugins_split_on_and_off_with_their_files(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)

    listing = setup.tab("plugins")

    tool = group(listing, "Turned on")["entries"][0]
    assert tool["title"] == "tool" and tool["description"] == "A tool plugin"
    assert tool["toggle"] == {"plugin": "tool@market", "enabled": True}
    assert tool["badges"] == [
        "1.0.0",
        "from someone/market",
        "also local in 1 project(s)",
    ]
    assert tool["path"] == ".claude-plugin/plugin.json"
    assert "skills/lint/SKILL.md" in [c["path"] for c in tool["children"]]
    idle = group(listing, "Installed, turned off")["entries"][0]
    assert idle["toggle"] == {"plugin": "idle@market", "enabled": False}


def test_a_plugin_that_the_claude_ai_sync_keeps_is_listed(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)
    account = setup.claude / "plugins" / "synced" / "acct_org"
    write_json(
        account / "seams" / ".claude-plugin" / "plugin.json",
        {"name": "seams", "description": "Maps modules", "version": "2.0.0"},
    )
    write(account / "seams" / "skills" / "map" / "SKILL.md", "---\nname: map\n---\n")
    # The sync's own folders hold staged and trashed copies, which are not live.
    manifest = Path(".claude-plugin") / "plugin.json"
    write_json(account / ".staging" / "1" / "staged" / manifest, {})
    write_json(
        setup.claude / "plugins" / "synced" / ".trash" / "x" / "gone" / manifest, {}
    )

    listing = setup.tab("plugins")

    synced = group(listing, "Synced from claude.ai")["entries"]
    assert titles(synced) == ["seams"]
    assert "toggle" not in synced[0]
    assert synced[0]["badges"][:2] == ["2.0.0", "from claude.ai"]
    assert "skills/map/SKILL.md" in [c["path"] for c in synced[0]["children"]]
    opened = setup.read("plugin:seams@claude.ai", "skills/map/SKILL.md")
    assert opened["editable"] is False


def test_the_plugin_groups_count_loaded_and_unloaded_files_apart(
    tmp_path: Path,
) -> None:
    setup = config_setup(tmp_path)
    idle = tmp_path / "plugin-cache" / "idle"
    write(idle / "skills" / "rest" / "SKILL.md", "---\nname: rest\n---\n")
    write(idle / "README.md", "# Idle\n")

    listing = setup.tab("plugins")

    # tool: plugin.json, hooks.json, .mcp.json, README.md and its one skill.
    assert group(listing, "Turned on")["detail"] == (
        "Files Claude Code loads from these plugins: 5."
    )
    # idle: plugin.json, README.md and its one skill.
    assert group(listing, "Installed, turned off")["detail"] == (
        "Files in these plugins that Claude Code skips: 3."
    )


def test_mcp_names_servers_and_hides_values(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)

    listing = setup.tab("mcp")

    web = group(listing, "Your servers (~/.claude.json)")["entries"][0]
    assert web["badges"] == ["http", "user"] and web["source"] is None
    assert web["description"] == "https://example.test\nenv: Authorization"
    local = group(listing, "Demo (local, ~/.claude.json)")["entries"][0]
    assert local["title"] == "local-db"
    project = group(listing, "Demo (.mcp.json)")["entries"][0]
    assert project["description"] == "proj-mcp\nenv: KEY"
    assert project["find"] == '"proj"'
    assert titles(group(listing, "Plugin tool")["entries"]) == ["tool-server", "inline"]
    assert "secret" not in json.dumps(listing)


def test_mcp_shows_no_token_from_arguments_or_urls(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)
    servers = {
        "args": {"command": "npx", "args": ["-y", "pkg", "--api-key", "sk-tok1"]},
        "inline": {"command": "srv --token tok2"},
        "spaced": {"command": "C:\\Program Files\\Srv\\srv.exe"},
        "query": {"url": "https://u:tok3@mcp.test:8443/tok4/sse?key=tok5"},
        "broken": {"url": "https://mcp.test:port/"},
    }
    write_json(setup.claude / ".claude.json", {"mcpServers": servers})

    entries = group(setup.tab("mcp"), "Your servers (~/.claude.json)")["entries"]

    assert [(e["title"], e["description"]) for e in entries] == [
        ("args", "npx"),
        ("inline", "srv"),
        ("spaced", "srv.exe"),
        ("query", "https://mcp.test:8443"),
        ("broken", "a URL"),
    ]
    assert "tok" not in json.dumps(entries)


def test_an_unknown_tab_is_404(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)

    assert setup.client.get("/api/config/tabs/nope").status_code == 404


# Reading and writing


def test_a_file_reads_with_its_hash_and_rule(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)

    view = setup.read("user", "CLAUDE.md")

    assert view["content"] == "# Everywhere\n"
    assert view["hash"] == store.digest(b"# Everywhere\n")
    assert view["kind"] == "instructions" and view["format"] == "markdown"
    assert view["editable"] is True and view["deletable"] is False
    missing = setup.read("user", "rules/new.md")
    assert missing["exists"] is False and missing["hash"] is None


def test_a_save_needs_the_hash_it_started_from(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)
    view = setup.read("user", "CLAUDE.md")

    saved = setup.save("user", "CLAUDE.md", "# Changed\n", view["hash"])
    assert saved.status_code == 200
    assert saved.json()["hash"] == store.digest(b"# Changed\n")
    assert (setup.claude / "CLAUDE.md").read_text(encoding="utf-8") == "# Changed\n"

    stale = setup.save("user", "CLAUDE.md", "# Mine\n", view["hash"])
    assert stale.status_code == 409
    assert stale.json() == {
        "error": "The file changed on disk since you opened it.",
        "hash": saved.json()["hash"],
    }
    assert (
        setup.save("user", "CLAUDE.md", "# Mine\n", stale.json()["hash"]).status_code
        == 200
    )


def test_create_writes_a_new_file_only(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)

    exists = setup.save("user", "CLAUDE.md", "x", None)
    assert exists.status_code == 409
    assert exists.json()["error"] == "A file with that name already exists."

    created = setup.save(
        "user", f"{setup.memory}/new.md", "---\nname: new\n---\n", None
    )
    assert created.status_code == 200
    assert (setup.claude / setup.memory / "new.md").is_file()
    gone = setup.save("user", "rules/never.md", "x", store.digest(b"x"))
    assert gone.status_code == 409 and gone.json()["hash"] is None
    assert not list((setup.claude / setup.memory).glob("*.beehaiive"))


def test_delete_needs_a_deletable_file_and_its_hash(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)
    path = f"{setup.memory}/stray.md"
    view = setup.read("user", path)

    claude_md = setup.read("user", "CLAUDE.md")
    assert setup.delete("user", "CLAUDE.md", claude_md["hash"]).status_code == 403
    assert setup.delete("user", path, "0" * 64).status_code == 409
    assert setup.delete("user", path, view["hash"]).json() == {"deleted": True}
    assert not (setup.claude / path).exists()
    assert setup.delete("user", path, view["hash"]).status_code == 404


def test_a_save_keeps_line_endings_and_the_bom(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)
    script = setup.claude / "hooks" / "guard.py"
    script.write_bytes(codecs.BOM_UTF8 + b"a\r\nb\r\n")
    view = setup.read("user", "hooks/guard.py")
    assert view["content"] == "a\r\nb\r\n"

    setup.save("user", "hooks/guard.py", "a\nb\nc\n", view["hash"])

    assert script.read_bytes() == codecs.BOM_UTF8 + b"a\r\nb\r\nc\r\n"
    lf = setup.claude / "hooks" / "lf.sh"
    lf.write_bytes(b"x\n")
    setup.save("user", "hooks/lf.sh", "x\r\ny\r\n", store.digest(b"x\n"))
    assert lf.read_bytes() == b"x\ny\n"


@pytest.mark.parametrize(
    ("source", "path", "content", "error"),
    [
        ("user", "settings.json", "{,}", "This is not valid JSON (line 1, column 2)."),
        ("user", "settings.json", "[]", "This file must hold one JSON object."),
        (
            "archon",
            "config.yaml",
            "a: [1\n",
            "This is not valid YAML (line 2, column 1).",
        ),
    ],
)
def test_broken_json_and_yaml_are_refused(
    tmp_path: Path, source: str, path: str, content: str, error: str
) -> None:
    setup = config_setup(tmp_path)
    view = setup.read(source, path)

    refused = setup.save(source, path, content, view["hash"])

    assert refused.status_code == 400
    assert refused.json() == {"error": error}


def test_keybindings_need_only_be_json(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)

    created = setup.save("user", "keybindings.json", "[]\n", None)

    assert created.status_code == 200
    assert (
        setup.save("user", "keybindings.json", "[", created.json()["hash"]).status_code
        == 400
    )


def test_read_only_files_refuse_saves(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)

    env = setup.read("archon", ".env")
    assert env["editable"] is False
    assert env["content"] == "TOKEN=********\n# OLD=********\n********\n"
    assert setup.save("archon", ".env", "TOKEN=x\n", env["hash"]).status_code == 403
    plugin = "plugin:tool@market"
    readme = setup.read(plugin, "README.md")
    assert readme["editable"] is False and "publish" in readme["reason"]
    assert setup.save(plugin, "README.md", "x", readme["hash"]).status_code == 403
    synced = "skills/synced/abc/doc/SKILL.md"
    view = setup.read("user", synced)
    assert setup.save("user", synced, "x", view["hash"]).status_code == 403


def test_binary_and_oversized_files_are_not_edited(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)
    (setup.claude / "hooks" / "tool.bin").write_bytes(b"\x00\x01")
    binary = setup.read("user", "hooks/tool.bin")
    assert binary["editable"] is False and binary["content"] == ""
    assert setup.save("user", "hooks/tool.bin", "x", binary["hash"]).status_code == 415
    (setup.claude / "hooks" / "big.sh").write_bytes(b"x" * (store.MAX_BYTES + 1))
    big = setup.read("user", "hooks/big.sh")
    assert big["editable"] is False
    assert setup.save("user", "hooks/big.sh", "x", big["hash"]).status_code == 413
    huge = "x" * (store.MAX_BYTES + 1)
    assert setup.save("user", "hooks/new.sh", huge, None).status_code == 413


@pytest.mark.parametrize(
    "path",
    [
        "../secret.md",
        "rules/../../secret.md",
        "rules/./style.md",
        "/etc/passwd",
        "C:/Windows/win.ini",
        "rules\\style.md",
        "rules//style.md",
        "",
        "rules/style.md.",
        "rules/style.md ",
        "/".join(["commands"] * 12 + ["x.md"]),
        ".credentials.json",
        "skills/.trash/old/SKILL.md",
        "skills/synced/abc/.staging/9/doc/SKILL.md",
        "projects/x/memory/notes.txt",
        "rules",
        ".git/config",
    ],
)
def test_paths_outside_the_rules_are_refused(tmp_path: Path, path: str) -> None:
    setup = config_setup(tmp_path)

    response = setup.client.get(
        "/api/config/file", params={"source": "user", "path": path}
    )

    assert response.status_code in (400, 404), path
    assert "secret" not in response.text


def test_a_folder_named_like_a_file_is_refused(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)
    (setup.claude / "rules" / "dir.md").mkdir()

    response = setup.client.get(
        "/api/config/file", params={"source": "user", "path": "rules/dir.md"}
    )

    assert response.status_code == 400
    assert response.json() == {"error": "That is a folder, not a file."}


@pytest.mark.parametrize(
    ("source", "status"),
    [
        ("nope", 400),
        ("project:000000000000", 404),
        ("plugin:gone@market", 404),
        ("user:x", 400),
    ],
)
def test_unknown_sources_are_refused(tmp_path: Path, source: str, status: int) -> None:
    setup = config_setup(tmp_path)

    response = setup.client.get(
        "/api/config/file", params={"source": source, "path": "CLAUDE.md"}
    )

    assert response.status_code == status


def link_folder(link: Path, target: Path) -> None:
    """A symbolic link where allowed, else a Windows junction (no admin needed)."""
    try:
        os.symlink(target, link, target_is_directory=True)
        return
    except OSError:
        pass
    if sys.platform != "win32":
        pytest.skip("this machine cannot link folders")
    import _winapi

    _winapi.CreateJunction(str(target), str(link))


def test_a_linked_folder_out_of_the_source_is_refused(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)
    outside = tmp_path / "outside-skill"
    write(outside / "SKILL.md", "---\nname: escape\n---\n")
    link_folder(setup.claude / "skills" / "escape", outside)
    path = "skills/escape/SKILL.md"

    read = setup.client.get("/api/config/file", params={"source": "user", "path": path})
    saved = setup.save("user", path, "changed", store.digest(b"x"))

    assert read.status_code == 404 and saved.status_code == 404
    assert titles(group(setup.tab("skills"), "Your skills")["entries"]) == ["quiet"]
    assert (outside / "SKILL.md").read_bytes() == b"---\nname: escape\n---\n"


def test_a_link_out_of_the_source_is_refused(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)
    outside = write(tmp_path / "outside.md", "secret")
    try:
        os.symlink(outside, setup.claude / "rules" / "link.md")
    except OSError:
        pytest.skip("this machine cannot create symbolic links")

    response = setup.client.get(
        "/api/config/file", params={"source": "user", "path": "rules/link.md"}
    )

    assert response.status_code == 404


@pytest.mark.parametrize(
    ("tab", "folder", "name", "title"),
    [
        ("instructions", "claude", "CLAUDE.md", "Every project"),
        ("settings", "claude", "settings.json", "Every project"),
        ("archon", "archon", "config.yaml", "Archon home"),
    ],
)
def test_a_main_file_linked_out_is_listed_not_opened(
    tmp_path: Path, tab: str, folder: str, name: str, title: str
) -> None:
    setup = config_setup(tmp_path)
    home: Path = getattr(setup, folder)
    outside = write(tmp_path / "dotfiles" / name, "{}\n")
    (home / name).unlink(missing_ok=True)
    try:
        os.symlink(outside, home / name)
    except OSError:
        pytest.skip("this machine cannot create symbolic links")

    first = group(setup.tab(tab), title)["entries"][0]

    assert first["title"] == name and first["source"] is None
    assert first["badges"] == ["not opened here"]
    assert "link to a place outside" in first["description"]


def test_a_pinned_entry_explains_a_refusal(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)
    outside = tmp_path / "outside-skill"
    write(outside / "SKILL.md", "---\nname: escape\n---\n")
    link_folder(setup.claude / "skills" / "escape", outside)
    source = Source("user", setup.claude, USER_RULES)

    refused = pinned(source, "skills/escape/SKILL.md")
    kept = pinned(source, "CLAUDE.md", "Yours")

    assert refused["source"] is None and refused["badges"] == ["not opened here"]
    assert "link to a place outside" in str(refused["description"])
    assert kept["source"] == "user" and kept["description"] == "Yours"


def test_writes_need_the_header_and_a_real_hash(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)
    body = {"source": "user", "path": "CLAUDE.md", "content": "x", "baseHash": None}

    assert setup.client.put("/api/config/file", json=body).status_code == 403
    bad = setup.save("user", "CLAUDE.md", "x", "not-a-hash")
    assert bad.status_code == 400 and bad.json() == {
        "error": "That is not a file hash."
    }
    bad_delete = setup.delete("user", "rules/style.md", "zz")
    assert bad_delete.status_code == 400
    assert (setup.claude / "CLAUDE.md").read_text(encoding="utf-8") == "# Everywhere\n"


def test_a_change_during_the_save_is_a_conflict(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = config_setup(tmp_path)
    view = setup.read("user", "CLAUDE.md")
    original = store.encode

    def racing(content: str, like: bytes | None) -> bytes:
        (setup.claude / "CLAUDE.md").write_bytes(b"# Theirs\n")
        return original(content, like)

    monkeypatch.setattr(store, "encode", racing)
    response = setup.save("user", "CLAUDE.md", "# Mine\n", view["hash"])

    assert response.status_code == 409
    assert response.json() == {
        "error": "The file changed on disk while saving.",
        "hash": store.digest(b"# Theirs\n"),
    }
    assert (setup.claude / "CLAUDE.md").read_bytes() == b"# Theirs\n"
    assert not list(setup.claude.glob(".CLAUDE.md.*"))


def test_a_file_another_program_holds_answers_423(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = config_setup(tmp_path)
    view = setup.read("user", "CLAUDE.md")
    sleeps: list[float] = []

    def held(_source: object, _target: object) -> None:
        raise PermissionError("in use")

    monkeypatch.setattr(store.os, "replace", held)
    monkeypatch.setattr(store.time, "sleep", sleeps.append)
    response = setup.save("user", "CLAUDE.md", "# Mine\n", view["hash"])

    assert response.status_code == 423
    assert len(sleeps) == store.REPLACE_ATTEMPTS - 1
    assert not list(setup.claude.glob(".CLAUDE.md.*"))


def test_a_failed_write_answers_500(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = config_setup(tmp_path)
    view = setup.read("user", "CLAUDE.md")

    def broken(_source: object, _target: object) -> None:
        raise OSError("disk full")

    monkeypatch.setattr(store.os, "replace", broken)

    assert setup.save("user", "CLAUDE.md", "x", view["hash"]).status_code == 500


def test_a_failed_mode_change_leaves_no_temporary_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    setup = config_setup(tmp_path)
    view = setup.read("user", "CLAUDE.md")

    def broken(_path: object, _mode: int) -> None:
        raise OSError("not permitted")

    monkeypatch.setattr(store.os, "chmod", broken)

    assert setup.save("user", "CLAUDE.md", "x", view["hash"]).status_code == 500
    assert [p.name for p in setup.claude.glob(".CLAUDE.md.*")] == []
    assert (setup.claude / "CLAUDE.md").read_text(encoding="utf-8") == "# Everywhere\n"


@pytest.mark.skipif(sys.platform == "win32", reason="Windows has no mode bits")
def test_a_save_keeps_the_file_mode(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)
    script = write(setup.claude / "hooks" / "run.sh", "echo hi\n")
    script.chmod(0o755)
    view = setup.read("user", "hooks/run.sh")

    saved = setup.save("user", "hooks/run.sh", "echo bye\n", view["hash"])
    created = setup.save("user", "rules/new.md", "# New\n", None)

    assert saved.status_code == 200 and created.status_code == 200
    assert stat.S_IMODE(script.stat().st_mode) == 0o755
    assert stat.S_IMODE((setup.claude / "rules" / "new.md").stat().st_mode) == 0o644


# Plugins


def test_the_plugin_switch_changes_only_enabled_plugins(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)
    settings = setup.claude / "settings.json"
    before = json.loads(settings.read_text(encoding="utf-8"))

    response = setup.client.put(
        "/api/config/plugins/idle@market", json={"enabled": True}, headers=ACTION
    )

    assert response.json() == {"plugin": "idle@market", "enabled": True}
    after = json.loads(settings.read_text(encoding="utf-8"))
    assert after == before | {
        "enabledPlugins": {"tool@market": True, "idle@market": True}
    }
    assert settings.read_text(encoding="utf-8").endswith("}\n")


def test_the_plugin_switch_refuses_what_it_cannot_change(tmp_path: Path) -> None:
    setup = config_setup(tmp_path)

    def switch(plugin: str) -> int:
        return setup.client.put(
            f"/api/config/plugins/{plugin}", json={"enabled": False}, headers=ACTION
        ).status_code

    assert switch("gone@market") == 404
    assert switch("bad%20id!") == 404
    (setup.claude / "settings.json").write_text("[1]", encoding="utf-8")
    assert switch("tool@market") == 409
    (setup.claude / "settings.json").unlink()
    assert switch("tool@market") == 200
    created = json.loads((setup.claude / "settings.json").read_text(encoding="utf-8"))
    assert created == {"enabledPlugins": {"tool@market": False}}
