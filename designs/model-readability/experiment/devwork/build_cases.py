"""Build test cases from final messages the readability gate rejected.

Replays each top-level transcript the way the gate reads it (the gate's own
gate_transcript.py, imported read-only from the dod-guard source repo). Each
time the gate's feedback appears, the assistant text just before it is a
rejected draft. The case keeps what the gate saw at that moment (the owner's
request, the last message they replied to, whether an event started the
turn) and the final message the turn ended with once the gate let it through.

Writes data/cases.jsonl (every eligible case) and data/picked.json (the test
cases). Both hold private transcript text and are ignored by git.
"""

from __future__ import annotations

import json
import random
import re
import sys
from dataclasses import replace
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
HOOKS = (
    Path.home() / "mcp-servers" / "dod-guard" / "plugins" / "readability-gate" / "hooks"
)
sys.path.insert(0, str(HOOKS))
import gate_transcript as gt  # noqa: E402

PROJECTS = Path.home() / ".claude" / "projects"
GATE_FEEDBACK = "would have to work too hard to read"
# ASSUMPTION: G--Lily holds personal, non-development sessions; the test is development work.
SKIP_PROJECT = re.compile(r"Temp|scratchpad|G--Lily", re.I)
SKIP_SESSION = {"6c80f832-6a36-4ddc-ac51-0e1bb51397c2"}  # this study's own session
MODELS = {"claude-opus-5-5", "claude-sonnet-5-5"}
FENCE = re.compile(r"^```.*?^```", re.S | re.M)
PICK = 12
SEED = 20261125


def feedback_text(entry: dict[str, Any]) -> str:
    if entry.get("type") != "user" or entry.get("isSidechain"):
        return ""
    return gt.joined_text(gt.content_of(entry))


def eligible(text: str) -> bool:
    # ASSUMPTION: the blind writer returns prose, so drafts built around a
    # table or mostly code are left out; 120 to 800 prose words covers a
    # normal end-of-turn message.
    lines = text.splitlines() or [""]
    code = sum(m.group(0).count("\n") + 1 for m in FENCE.finditer(text))
    words = len(FENCE.sub(" ", text).split())
    return (
        120 <= words <= 800
        and code / len(lines) < 0.3
        and not any(ln.lstrip().startswith("|") for ln in lines)
    )


def scan(path: Path) -> list[dict[str, Any]]:
    cases: list[dict[str, Any]] = []
    seen, last_text, last_model, last_ts = gt.Seen(), "", "", ""
    open_cases: list[dict[str, Any]] = []
    for entry in gt.read_entries(str(path)):
        text = gt.assistant_text(entry)
        if text:
            last_text = text
            last_model = str((entry.get("message") or {}).get("model") or "")
            last_ts = str(entry.get("timestamp") or "")
            continue
        if GATE_FEEDBACK in feedback_text(entry) and last_text:
            snap = replace(seen)
            open_cases.append(
                {
                    "session": path.stem,
                    "project": path.parent.name,
                    "ts": last_ts,
                    "model": last_model,
                    "draft": last_text,
                    "request": snap.request,
                    "last_read": snap.last_read,
                    "by_event": snap.by_event,
                }
            )
            continue
        if gt.starts_turn(entry):
            for case in open_cases:  # the turn ended: last_text is what got through
                case["accepted"] = last_text
                case["rejections"] = len(open_cases)
                cases.append(case)
            open_cases = []
            seen.start_turn(entry, last_text)
            last_text = ""
    return cases


def main() -> None:
    (HERE / "data").mkdir(exist_ok=True)
    cases: list[dict[str, Any]] = []
    for path in sorted(PROJECTS.glob("*/*.jsonl")):
        if SKIP_PROJECT.search(path.parent.name) or path.stem in SKIP_SESSION:
            continue
        cases += scan(path)
    good = [
        c
        for c in cases
        if c["model"] in MODELS
        and eligible(c["draft"])
        and c.get("accepted")
        and c["accepted"] != c["draft"]
    ]
    for i, c in enumerate(good):
        c["id"] = f"d{i:04d}"
    with (HERE / "data" / "cases.jsonl").open("w", encoding="utf-8") as fh:
        for c in good:
            fh.write(json.dumps(c) + "\n")
    rng = random.Random(SEED)
    order = good[:]
    rng.shuffle(order)
    picked: list[dict[str, Any]] = []
    # Only 18 sessions in 3 main projects hold gate rejections, so a session
    # may give 2 cases and a project 4.
    per_session: dict[str, int] = {}
    per_project: dict[str, int] = {}
    for c in order:
        if (
            per_session.get(c["session"], 0) >= 2
            or per_project.get(c["project"], 0) >= 4
        ):
            continue
        if not c["request"] or c["by_event"]:
            continue  # ASSUMPTION: test turns the owner started, so the request is the question
        picked.append(c)
        per_session[c["session"]] = per_session.get(c["session"], 0) + 1
        per_project[c["project"]] = per_project.get(c["project"], 0) + 1
        if len(picked) == PICK:
            break
    (HERE / "data" / "picked.json").write_text(
        json.dumps(picked, indent=1), encoding="utf-8"
    )
    print(
        f"gate rejections {len(cases)}, eligible {len(good)}, picked {len(picked)} "
        f"from {len(per_project)} projects; models "
        + ", ".join(
            f"{m} {sum(c['model'] == m for c in picked)}" for m in sorted(MODELS)
        )
    )


if __name__ == "__main__":
    main()
