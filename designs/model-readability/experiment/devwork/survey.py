"""Collect the owner-facing messages from real development sessions.

Walks the top-level Claude Code transcripts under ~/.claude/projects and keeps
each assistant message that a person actually read: the last assistant text
before the next real user message ("final"), or before a Stop-hook rejection
("draft", the model's first attempt that the readability gate sent back).

Writes data/candidates.jsonl next to this script. That file holds excerpts of
private transcripts and is ignored by git.

Run with the system Python from the BeeHAIve repository root on sys.path, so
the transcript helpers in beehaiive/records.py read every field.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parents[3]
sys.path.insert(0, str(REPO))
from beehaiive.records import as_dict, as_list, dig, get_str  # noqa: E402

PROJECTS = Path.home() / ".claude" / "projects"
OUT = HERE / "data" / "candidates.jsonl"
# ASSUMPTION: project folders under the temp dir belong to scripted `claude -p`
# runs from this study, not to development work.
SKIP_PROJECT = re.compile(r"Temp|scratchpad", re.I)
SKIP_SESSION = {"6c80f832-6a36-4ddc-ac51-0e1bb51397c2"}  # this study's own session
FENCE = re.compile(r"^```.*?^```", re.S | re.M)


def assistant_text(rec: dict[str, object]) -> str:
    parts: list[str] = []
    for item in as_list(dig(rec, "message", "content")):
        block = as_dict(item)
        if get_str(block, "type") == "text":
            parts.append(get_str(block, "text") or "")
    return "\n".join(p for p in parts if p.strip())


def user_text(rec: dict[str, object]) -> str | None:
    """Text of a user record a person or hook wrote; None for tool results."""
    content = dig(rec, "message", "content")
    if isinstance(content, str):
        return content
    texts: list[str] = []
    for item in as_list(content):
        block = as_dict(item)
        kind = get_str(block, "type")
        if kind == "tool_result":
            return None
        if kind == "text":
            texts.append(get_str(block, "text") or "")
    return "\n".join(texts) if texts else None


def shape(text: str) -> dict[str, object]:
    lines = text.splitlines() or [""]
    code = sum(m.group(0).count("\n") + 1 for m in FENCE.finditer(text))
    prose = FENCE.sub(" ", text)
    return {
        "words": len(prose.split()),
        "code_share": round(code / len(lines), 2),
        "table_lines": sum(1 for ln in lines if ln.lstrip().startswith("|")),
    }


def scan(path: Path, out: list[dict[str, object]]) -> None:
    last: dict[str, object] | None = None
    request = ""
    with path.open("rb") as fh:
        for raw in fh:
            if b'"type":"assistant"' in raw and b'"type":"text"' in raw:
                rec = as_dict(json.loads(raw))
                if rec is None or rec.get("isSidechain") is True:
                    continue
                text = assistant_text(rec)
                if text:
                    last = {
                        "model": get_str(as_dict(rec.get("message")), "model"),
                        "ts": get_str(rec, "timestamp"),
                        "text": text,
                    }
            elif b'"type":"user"' in raw and b"tool_use_id" not in raw:
                rec = as_dict(json.loads(raw))
                if rec is None or rec.get("isSidechain") is True:
                    continue
                said = user_text(rec)
                if said is None:
                    continue
                gated = "Stop hook feedback" in said
                if rec.get("isMeta") is True and not gated:
                    continue
                if last is not None:
                    out.append(
                        {
                            "session": path.stem,
                            "project": path.parent.name,
                            "kind": "draft" if gated else "final",
                            "request": request[:2000],
                            **last,
                            **shape(str(last["text"])),
                        }
                    )
                    last = None
                if not gated and not said.lstrip().startswith("<"):
                    request = said


def main() -> None:
    OUT.parent.mkdir(parents=True, exist_ok=True)
    found: list[dict[str, object]] = []
    files = [
        p
        for p in PROJECTS.glob("*/*.jsonl")
        if not SKIP_PROJECT.search(p.parent.name) and p.stem not in SKIP_SESSION
    ]
    for path in files:
        try:
            scan(path, found)
        except (OSError, ValueError) as exc:
            print(f"skip {path.name}: {exc}", file=sys.stderr)
    with OUT.open("w", encoding="utf-8") as fh:
        for row in found:
            fh.write(json.dumps(row) + "\n")
    print(f"{len(files)} transcripts, {len(found)} messages")


if __name__ == "__main__":
    main()
