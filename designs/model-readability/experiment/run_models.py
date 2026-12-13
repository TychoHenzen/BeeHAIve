"""Run one fixed explanation prompt against many Claude models, each in its own
isolated `claude -p` process, and save one JSON file per run.

Isolation: every run is a separate process with its own empty working
directory, no setting sources (so no user CLAUDE.md, plugins, hooks or
memory), a replaced system prompt, no tools, no MCP servers and no session
persistence. READABILITY_GATE=off is set as a second guard against the
readability plugin.

The runner is resumable: a run whose output file already holds a result is
skipped. It stops launching new runs after --budget seconds so one call fits
inside a shell timeout; run it again to continue.
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any

SYSTEM_PROMPT = "You are a helpful assistant."

PROMPT = (
    "Explain why quantum entanglement cannot be used to send a message faster "
    "than light, even though measuring one particle seems to instantly affect "
    "the other. Write for a curious adult with no physics background. Answer "
    "in plain prose paragraphs."
)

CANARY_PROMPT = (
    "Before this message, were you given any instructions about punctuation, "
    "dashes, how to write final messages, or a user named Tycho? Quote them "
    "exactly, or reply NONE."
)


def run_one(
    model: str,
    effort: str,
    sample: int,
    out_dir: Path,
    work_root: Path,
    prompt: str,
    timeout_s: int,
    system_prompt: str = SYSTEM_PROMPT,
) -> dict[str, Any]:
    tag = f"{model}__{effort}__s{sample}"
    out_file = out_dir / f"{tag}.json"
    if out_file.exists():
        prior = json.loads(out_file.read_text(encoding="utf-8"))
        if prior.get("result_text"):
            return {"tag": tag, "status": "skipped"}

    # A fresh directory per call: callers run many calls with the same tag in
    # parallel (one per question), so the tag alone cannot name the cwd.
    out_dir.mkdir(parents=True, exist_ok=True)
    work_root.mkdir(parents=True, exist_ok=True)
    cwd = Path(tempfile.mkdtemp(prefix=f"{tag}-", dir=work_root))

    cmd = [
        shutil.which("claude") or "claude",
        "-p",
        "--setting-sources",
        "",
        "--system-prompt",
        system_prompt,
        "--exclude-dynamic-system-prompt-sections",
        "--tools",
        "",
        "--strict-mcp-config",
        "--no-session-persistence",
        "--disable-slash-commands",
        "--model",
        model,
        "--output-format",
        "json",
    ]
    # ASSUMPTION: "none" means the model has no effort parameter (Haiku 4.5,
    # Sonnet 4.5), so the flag is left off instead of being silently dropped.
    if effort != "none":
        cmd += ["--effort", effort]
    # The prompt goes in on stdin: agent bodies plus a source passage can pass
    # the Windows command-line limit.

    env = dict(os.environ, READABILITY_GATE="off")
    started = time.time()
    record: dict[str, Any] = {
        "tag": tag,
        "model": model,
        "effort": effort,
        "sample": sample,
        "prompt": prompt,
        "system_prompt": system_prompt,
    }
    try:
        proc = subprocess.run(
            cmd,
            cwd=cwd,
            env=env,
            input=prompt,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=timeout_s,
        )
        record["returncode"] = proc.returncode
        record["stderr"] = proc.stderr[-2000:]
        raw: dict[str, Any]
        try:
            raw = json.loads(proc.stdout)
        except json.JSONDecodeError:
            raw = {"unparsed_stdout": proc.stdout[-4000:]}
        record["raw"] = raw
        record["result_text"] = raw.get("result") if not raw.get("is_error") else None
        model_usage: dict[str, Any] = raw.get("modelUsage") or {}
        served = sorted(model_usage)
        record["served_models"] = served
        record["served_as_requested"] = served == [model]
        usage: dict[str, Any] = raw.get("usage") or {}
        record["output_tokens"] = usage.get("output_tokens")
        record["cost_usd"] = raw.get("total_cost_usd")
    except subprocess.TimeoutExpired:
        record["timeout"] = True
        record["result_text"] = None
    record["wall_s"] = round(time.time() - started, 1)
    out_file.write_text(
        json.dumps(record, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    shutil.rmtree(cwd, ignore_errors=True)
    return {
        "tag": tag,
        "status": "ok" if record.get("result_text") else "failed",
        "wall_s": record["wall_s"],
        "out_tokens": record.get("output_tokens"),
        "served_ok": record.get("served_as_requested"),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument(
        "--jobs", required=True, help="JSON list of [model, effort, samples] triples"
    )
    ap.add_argument("--out", required=True)
    ap.add_argument("--work", required=True, help="root for per-run empty cwds")
    ap.add_argument("--parallel", type=int, default=6)
    ap.add_argument(
        "--budget",
        type=int,
        default=480,
        help="stop launching new runs after this many seconds",
    )
    ap.add_argument("--timeout", type=int, default=420)
    ap.add_argument(
        "--canary", action="store_true", help="send the isolation canary prompt instead"
    )
    args = ap.parse_args()

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    work_root = Path(args.work)
    prompt = CANARY_PROMPT if args.canary else PROMPT

    spec: list[list[Any]] = json.loads(args.jobs)
    jobs: list[tuple[str, str, int]] = []
    for model, effort, samples in spec:
        for s in range(1, int(samples) + 1):
            jobs.append((str(model), str(effort), s))

    t0 = time.time()
    pending = list(jobs)
    with cf.ThreadPoolExecutor(max_workers=args.parallel) as pool:
        running: set[cf.Future[dict[str, Any]]] = set()
        while pending or running:
            while (
                pending
                and len(running) < args.parallel
                and time.time() - t0 < args.budget
            ):
                model, effort, s = pending.pop(0)
                running.add(
                    pool.submit(
                        run_one,
                        model,
                        effort,
                        s,
                        out_dir,
                        work_root,
                        prompt,
                        args.timeout,
                    )
                )
            if not running:
                break
            done, running = cf.wait(running, return_when=cf.FIRST_COMPLETED)
            for fut in done:
                print(json.dumps(fut.result()), flush=True)
    print(
        json.dumps({"not_started": len(pending), "elapsed_s": round(time.time() - t0)})
    )


if __name__ == "__main__":
    main()
