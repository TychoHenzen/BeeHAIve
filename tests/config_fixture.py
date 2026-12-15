"""A small Claude Code and Archon setup on disk for the Config page tests."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient

from beehaiive.configfiles.policy import PolicyReader, no_policy
from beehaiive.configfiles.project import memory_folder_name, project_id
from tests.archon_fakes import ACTION, archon_harness


def write(path: Path, text: str) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(text.encode("utf-8"))
    return path


def write_json(path: Path, value: object) -> Path:
    return write(path, json.dumps(value, indent=2) + "\n")


@dataclass
class ConfigSetup:
    client: TestClient
    claude: Path
    archon: Path
    project: Path
    plugin: Path

    @property
    def project_source(self) -> str:
        return f"project:{project_id(self.project.resolve())}"

    @property
    def memory(self) -> str:
        return f"projects/{memory_folder_name(str(self.project))}/memory"

    def tab(self, name: str) -> Any:
        response = self.client.get(f"/api/config/tabs/{name}")
        assert response.status_code == 200, response.text
        return response.json()

    def read(self, source: str, path: str) -> Any:
        response = self.client.get(
            "/api/config/file", params={"source": source, "path": path}
        )
        assert response.status_code == 200, response.text
        return response.json()

    def save(self, source: str, path: str, content: str, base: str | None) -> Any:
        return self.client.put(
            "/api/config/file",
            json={"source": source, "path": path, "content": content, "baseHash": base},
            headers=ACTION,
        )

    def delete(self, source: str, path: str, hash_: str) -> Any:
        return self.client.delete(
            "/api/config/file",
            params={"source": source, "path": path, "hash": hash_},
            headers=ACTION,
        )


def group(listing: Any, title: str) -> Any:
    return next(g for g in listing["groups"] if g["title"] == title)


def titles(entries: Any) -> list[str]:
    return [e["title"] for e in entries]


def config_setup(tmp_path: Path, policy: PolicyReader = no_policy) -> ConfigSetup:
    harness = archon_harness(tmp_path, policy=policy)
    claude = tmp_path / "claude-home"
    archon = harness.home
    project = tmp_path / "work" / "Demo"
    plugin = tmp_path / "plugin-cache" / "tool"
    idle = tmp_path / "plugin-cache" / "idle"

    write(claude / "CLAUDE.md", "# Everywhere\n")
    write(
        claude / "rules" / "style.md", "---\ndescription: House style\n---\nBe brief.\n"
    )
    write_json(
        claude / "settings.json",
        {
            "hooks": {
                "PreToolUse": [
                    {
                        "matcher": "Bash",
                        "hooks": [
                            {
                                "type": "command",
                                "command": "python ~/.claude/hooks/guard.py",
                                "timeout": 5,
                            }
                        ],
                    }
                ],
                "SessionStart": [
                    {"hooks": [{"type": "command", "command": "echo hi"}]}
                ],
            },
            "enabledPlugins": {"tool@market": True, "idle@market": False},
            "skillOverrides": {"quiet": "off"},
        },
    )
    write(claude / ".credentials.json", '{"token": "secret"}')
    write(
        claude / "agents" / "helper.md", "---\nname: helper\ndescription: Helps\n---\n"
    )
    write(
        claude / "commands" / "deploy" / "ship.md", "---\ndescription: Ship it\n---\n"
    )
    write(claude / "hooks" / "guard.py", "print('ok')\n")
    write(
        claude / "skills" / "quiet" / "SKILL.md",
        "---\nname: quiet\ndescription: Hush\n---\n",
    )
    write(claude / "skills" / "quiet" / "scripts" / "run.py", "pass\n")
    write(
        claude / "skills" / "synced" / "abc" / "doc" / "SKILL.md",
        "---\nname: doc\n---\n",
    )
    write(claude / "skills" / ".trash" / "old" / "SKILL.md", "---\nname: old\n---\n")

    memory = claude / "projects" / memory_folder_name(str(project)) / "memory"
    write(
        memory / "MEMORY.md", "- [Fact](fact.md) - a fact\n- [Gone](gone.md) - lost\n"
    )
    write(
        memory / "fact.md",
        "---\nname: fact\ndescription: A fact\nmetadata:\n  type: project\n---\nBody\n",
    )
    write(memory / "stray.md", "---\nname: stray\ntype: feedback\n---\nBody\n")

    write_json(
        claude / "plugins" / "installed_plugins.json",
        {
            "version": 2,
            "plugins": {
                "tool@market": [
                    {"scope": "local", "projectPath": str(project)},
                    {"scope": "user", "installPath": str(plugin), "version": "1.0.0"},
                ],
                "idle@market": [
                    {"scope": "user", "installPath": str(idle), "version": "0.1.0"}
                ],
                "bad id!": [{"scope": "user", "installPath": str(idle)}],
            },
        },
    )
    write_json(
        claude / "plugins" / "known_marketplaces.json",
        {"market": {"source": {"source": "github", "repo": "someone/market"}}},
    )
    write_json(
        claude / ".claude.json",
        {
            "mcpServers": {
                "web": {
                    "type": "http",
                    "url": "https://example.test/mcp",
                    "headers": {"Authorization": "Bearer secret"},
                }
            },
            "projects": {
                str(project): {
                    "mcpServers": {
                        "local-db": {"command": "db", "env": {"PW": "secret"}}
                    }
                },
                str(tmp_path / "gone"): {},
            },
        },
    )

    write_json(
        plugin / ".claude-plugin" / "plugin.json",
        {
            "name": "tool",
            "description": "A tool plugin",
            "mcpServers": {"inline": {"command": "x"}},
        },
    )
    write(plugin / "skills" / "lint" / "SKILL.md", "---\nname: lint\n---\n")
    write_json(
        plugin / "hooks" / "hooks.json",
        {"hooks": {"Stop": [{"hooks": [{"type": "command", "command": "tool-stop"}]}]}},
    )
    write_json(plugin / ".mcp.json", {"tool-server": {"command": "tool-mcp"}})
    write(plugin / "README.md", "# Tool\n")
    write_json(idle / ".claude-plugin" / "plugin.json", {"name": "idle"})

    write(project / "CLAUDE.md", "# Demo\n")
    write_json(project / ".claude" / "settings.json", {"permissions": {}})
    write_json(
        project / ".mcp.json",
        {
            "mcpServers": {
                "proj": {"command": "proj-mcp", "args": ["--x"], "env": {"KEY": "v"}}
            }
        },
    )
    write(
        project / ".claude" / "skills" / "pskill" / "SKILL.md",
        "---\nname: pskill\n---\n",
    )
    write(project / ".claude" / "agents" / "pa.md", "---\nname: pa\n---\n")
    write(project / ".archon" / "workflows" / "flow.yaml", "name: flow\n")

    write(archon / "config.yaml", "assistants: {}\n")
    write(archon / ".env", "TOKEN=abc\n# OLD=xyz\nplain line\n")
    write(archon / "workflows" / "dod-guard" / "flow-a" / "flow.yaml", "name: a\n")
    write(archon / "workflows" / "top.yaml", "name: top\n")
    write(archon / "archon.db", "binary")

    return ConfigSetup(harness.client, claude, archon, project, plugin)
