"""Run SkillOpt's own trainer on the blind-rewrite environment.

Run with the SkillOpt venv's Python. Two patches, both outside SkillOpt's
code:

1. Isolation. SkillOpt's Claude backend calls `claude -p` with the user's
   settings (CLAUDE.md, plugins, hooks). The optimizer calls here go through
   a subprocess shim that forces no setting sources, no MCP servers, no
   session persistence and READABILITY_GATE=off, and logs the model served
   and the cost of every call.
2. One step per call. A shell call here is capped at ten minutes, so the
   runner exits right after the trainer saves the end of a step (or the
   baseline). The trainer resumes from runtime_state.json on the next call,
   and run_one's output cache makes a killed step cheap to redo.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import settings  # noqa: E402

REPO = settings.SCRATCH / "skillopt-repo"
sys.path.insert(0, str(REPO / "scripts"))
sys.path.insert(0, str(REPO))

import skillopt.engine.trainer as trainer_mod  # noqa: E402
import skillopt.model.claude_backend as claude_backend  # noqa: E402
import train  # noqa: E402  (SkillOpt's scripts/train.py)
from blindrewrite_env import BlindRewriteAdapter  # noqa: E402

sys.path.insert(0, str(HERE.parent / "devwork"))
from devrewrite_env import DevRewriteAdapter  # noqa: E402

OPTIMIZER_MODEL = "claude-opus-5-5"
CALL_LOG = HERE / "out" / "optimizer_calls.jsonl"  # set per run in main()


class IsolatedSubprocess:
    """Stands in for the `subprocess` module inside SkillOpt's Claude backend."""

    def __getattr__(self, name: str) -> Any:
        return getattr(subprocess, name)

    @staticmethod
    def run(
        cmd: list[str], *args: Any, **kwargs: Any
    ) -> subprocess.CompletedProcess[str]:
        cmd = list(cmd)
        if "--setting-sources" in cmd:
            cmd[cmd.index("--setting-sources") + 1] = ""
        else:
            cmd += ["--setting-sources", ""]
        if "--schema" in cmd:  # the CLI's flag is --json-schema
            cmd[cmd.index("--schema")] = "--json-schema"
        # ASSUMPTION: the analyst and merge calls are plain text in, JSON out,
        # with no attachments, so they need no tools and no Claude Code coding
        # preamble; replacing the system prompt keeps each call to SkillOpt's
        # own prompt (and cuts about $0.25 of preamble per call).
        if "--append-system-prompt-file" in cmd:
            cmd[cmd.index("--append-system-prompt-file")] = "--system-prompt-file"
        if "--model" in cmd:
            cmd[cmd.index("--model") + 1] = OPTIMIZER_MODEL
        else:
            cmd += ["--model", OPTIMIZER_MODEL]
        cmd += [
            "--strict-mcp-config",
            "--no-session-persistence",
            "--disable-slash-commands",
            "--tools",
            "",
            "--exclude-dynamic-system-prompt-sections",
        ]
        env = dict(kwargs.pop("env", None) or os.environ, READABILITY_GATE="off")
        started = time.time()
        proc: subprocess.CompletedProcess[str] = subprocess.run(
            cmd, *args, env=env, **kwargs
        )
        entry: dict[str, Any] = {
            "wall_s": round(time.time() - started, 1),
            "model_flag": cmd[cmd.index("--model") + 1] if "--model" in cmd else None,
            "returncode": proc.returncode,
        }
        try:
            raw = json.loads(proc.stdout)
            entry.update(
                served=sorted(raw.get("modelUsage") or {}),
                cost_usd=raw.get("total_cost_usd"),
            )
        except (json.JSONDecodeError, TypeError, AttributeError):
            entry["stdout_tail"] = str(proc.stdout)[-300:]
        with CALL_LOG.open("a", encoding="utf-8") as fh:
            fh.write(json.dumps(entry) + "\n")
        return proc


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--all", action="store_true", help="run to the end instead of one step"
    )
    ap.add_argument(
        "--canary", action="store_true", help="make one optimizer call and stop"
    )
    ap.add_argument("--config", default=str(HERE / "config.yaml"))
    ap.add_argument("--out", default=str(HERE / "out"))
    args = ap.parse_args()
    global CALL_LOG
    out_root = Path(args.out)
    out_root.mkdir(parents=True, exist_ok=True)
    CALL_LOG = out_root / "optimizer_calls.jsonl"
    claude_backend.set_optimizer_deployment(OPTIMIZER_MODEL)
    os.environ["CLAUDE_SETTING_SOURCES"] = ""
    claude_backend.subprocess = IsolatedSubprocess()

    if args.canary:
        reply, _ = claude_backend.chat_optimizer(
            "You are a helpful assistant.",
            "Before this message, were you given any instructions about punctuation, dashes, "
            "how to write final messages, or a user named Tycho? Quote them exactly, or reply NONE.",
        )
        # The CLI injects the signed-in account's email as context; keep it out of output.
        print("reply:", re.sub(r"[\w.%+-]+@[\w.-]+", "[email]", str(reply))[:1500])
        print("log:", CALL_LOG.read_text(encoding="utf-8").splitlines()[-1])
        return

    train._ENV_REGISTRY["blindrewrite"] = BlindRewriteAdapter
    train._ENV_REGISTRY["devrewrite"] = DevRewriteAdapter
    state_file = out_root / "runtime_state.json"
    start = (
        json.loads(state_file.read_text(encoding="utf-8")).get("last_completed_step")
        if state_file.exists()
        else None
    )
    original_save = trainer_mod._save_runtime_state

    def save_then_stop(out_root: str, state: dict[str, Any]) -> None:
        original_save(out_root, state)
        step = int(state.get("last_completed_step") or 0)
        if not args.all and (start is None or step > int(start)):
            print(f"\n[run_skillopt] saved step {step}; stopping this call", flush=True)
            sys.stdout.flush()
            os._exit(0)

    trainer_mod._save_runtime_state = save_then_stop
    sys.argv = [
        "train.py",
        "--config",
        args.config,
        "--cfg-options",
        f"out_root={out_root}",
    ]
    train.main()


if __name__ == "__main__":
    main()
