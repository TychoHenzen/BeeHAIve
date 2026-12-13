"""Gold claim lists and the coverage judge for the blind-rewrite optimization.

Both run on a fixed model that SkillOpt never edits, so the skill cannot win
by dropping information: coverage is always measured against a claim list
taken from the source, never against the contract the skill's own extractor
wrote.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path
from typing import Any, cast

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from run_models import run_one  # noqa: E402

JUDGE_MODEL = "claude-opus-5-5"
JUDGE_EFFORT = "medium"

# ASSUMPTION: examples and analogies are the writer's free choice (the skill's
# extractor throws them away by design), so they are not claims; a fact the
# source states through an example still is.
GOLD_PROMPT = (
    "Below is an explanation written to answer a question. List every "
    "distinct point a reader learns from it: facts, causes, mechanisms, "
    "caveats, exceptions and conclusions. Leave out the examples, analogies "
    "and framing it uses to get a point across, but keep any fact that an "
    "example states. Write each point as one short plain sentence in your own "
    "words, and give its strength as the source states it: always, usually, "
    "sometimes or never.\n\n"
    "Reply with JSON only, in this shape:\n"
    '{{"claims": [{{"claim": "...", "strength": "always"}}]}}\n\n'
    "Question:\n{question}\n\nExplanation:\n---\n{source}\n---"
)

JUDGE_PROMPT = (
    "Below is a numbered list of points and a text. For each point, decide "
    "whether a reader of the text would learn it.\n\n"
    "- kept: the text states or plainly implies it, at the same strength and "
    "with the same exceptions.\n"
    "- changed: the text covers it, but at a different strength, or without "
    "an exception the point carries.\n"
    "- missing: a reader would not learn it from the text.\n\n"
    "Wording, order, examples and analogies do not matter. Judge only the "
    "information.\n\n"
    "Reply with JSON only, in this shape, one entry per point:\n"
    '{{"verdicts": [{{"n": 1, "verdict": "kept", "note": "where or why"}}]}}\n\n'
    "Points:\n{points}\n\nText:\n---\n{text}\n---"
)

CHANGED_CREDIT = 0.5


def parse_json(text: str | None) -> dict[str, Any] | None:
    if not text:
        return None
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        data: Any = json.loads(m.group(0))
    except json.JSONDecodeError:
        return None
    return cast(dict[str, Any], data) if isinstance(data, dict) else None


def _dicts(value: Any) -> list[dict[str, Any]]:
    """The dict entries of a JSON list; anything else yields nothing."""
    if not isinstance(value, list):
        return []
    return [
        cast(dict[str, Any], v) for v in cast(list[Any], value) if isinstance(v, dict)
    ]


def _result(out_dir: Path, sample: int) -> str | None:
    path = out_dir / f"{JUDGE_MODEL}__{JUDGE_EFFORT}__s{sample}.json"
    text = json.loads(path.read_text(encoding="utf-8")).get("result_text")
    return str(text) if text else None


def gold_claims(
    question: str, source: str, out_dir: Path, work: Path
) -> list[dict[str, str]]:
    out_dir.mkdir(parents=True, exist_ok=True)
    run_one(
        JUDGE_MODEL,
        JUDGE_EFFORT,
        1,
        out_dir,
        work,
        GOLD_PROMPT.format(question=question, source=source),
        600,
    )
    data = parse_json(_result(out_dir, 1))
    claims = [
        {"claim": str(c["claim"]), "strength": str(c.get("strength", ""))}
        for c in _dicts((data or {}).get("claims"))
        if c.get("claim")
    ]
    if not claims:
        raise RuntimeError(f"no claim list in {out_dir}")
    return claims


def judge(
    claims: list[dict[str, str]], text: str, out_dir: Path, work: Path
) -> dict[str, Any]:
    """Return coverage in [0, 1] and the points the text missed or changed."""
    out_dir.mkdir(parents=True, exist_ok=True)
    points = "\n".join(
        f"{i}. {c['claim']} ({c['strength']})" for i, c in enumerate(claims, 1)
    )
    run_one(
        JUDGE_MODEL,
        JUDGE_EFFORT,
        1,
        out_dir,
        work,
        JUDGE_PROMPT.format(points=points, text=text),
        600,
    )
    data = parse_json(_result(out_dir, 1))
    rows = _dicts((data or {}).get("verdicts"))
    if not rows:
        return {"ok": False, "coverage": 0.0, "lost": []}
    verdict: dict[int, tuple[str, str]] = {}
    for v in rows:
        try:
            n = int(v.get("n", 0))
        except (TypeError, ValueError):
            continue
        verdict[n] = (str(v.get("verdict", "missing")).lower(), str(v.get("note", "")))
    credit = 0.0
    lost: list[str] = []
    kinds: list[str] = []
    for i, c in enumerate(claims, 1):
        kind, note = verdict.get(i, ("missing", "no verdict"))
        kinds.append(kind)
        if kind == "kept":
            credit += 1
        else:
            credit += CHANGED_CREDIT if kind == "changed" else 0.0
            lost.append(f"{kind}: {c['claim']} ({c['strength']}) - {note}")
    return {
        "ok": True,
        "coverage": credit / len(claims),
        "lost": lost,
        "verdicts": kinds,
    }
