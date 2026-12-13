"""Score a stratified sample of real development messages on the composite.

Reads data/candidates.jsonl (from survey.py), keeps mostly-prose messages of
150 to 700 words, samples each model and kind, and appends the readability
composite of each to data/scored.jsonl. Already scored messages are skipped,
so a call that hits the time cap can simply be repeated.

Run with any Python 3.12+; the scorer runs in its own process.
"""

from __future__ import annotations

import json
import random
import re
import sys
import time
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "skillopt"))
import settings  # noqa: E402
from readability_client import ReadabilityClient  # noqa: E402

CANDIDATES = HERE / "data" / "candidates.jsonl"
SCORED = HERE / "data" / "scored.jsonl"
FENCE = re.compile(r"^```.*?^```", re.S | re.M)
# Per (model, kind): how many to sample. Small groups are taken whole.
QUOTA = {
    ("claude-opus-5-5", "final"): 120,
    ("claude-opus-5-5", "draft"): 60,
    ("claude-sonnet-5-5", "final"): 80,
    ("claude-sonnet-5-5", "draft"): 40,
}
OTHER_QUOTA = 40
SEED = 20261125
BUDGET_S = 540


def key(row: dict[str, Any]) -> str:
    return f"{row['session']}|{row['ts']}"


def prose(text: str) -> str:
    return FENCE.sub("\n", text)


def main() -> None:
    rows = [
        json.loads(line) for line in CANDIDATES.read_text(encoding="utf-8").splitlines()
    ]
    pool = [
        r
        for r in rows
        if 150 <= r["words"] <= 700
        and r["code_share"] < 0.15
        and r["table_lines"] == 0
        and str(r["model"]).startswith("claude-")
    ]
    groups: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for r in pool:
        groups.setdefault((r["model"], r["kind"]), []).append(r)
    rng = random.Random(SEED)
    picked: list[dict[str, Any]] = []
    for g, members in sorted(groups.items()):
        rng.shuffle(members)
        picked += members[: QUOTA.get(g, OTHER_QUOTA)]
    done = (
        {
            json.loads(line)["key"]
            for line in SCORED.read_text(encoding="utf-8").splitlines()
        }
        if SCORED.exists()
        else set()
    )
    todo = [r for r in picked if key(r) not in done]
    print(
        f"sample {len(picked)}, already scored {len(done)}, to do {len(todo)}",
        flush=True,
    )
    scorer = ReadabilityClient(
        settings.SCORER_PYTHON,
        settings.SCORER_PYTHONPATH,
        settings.STATS,
        settings.NLTK_DIR,
    )
    start = time.time()
    with SCORED.open("a", encoding="utf-8") as fh:
        for i, r in enumerate(todo):
            if time.time() - start > BUDGET_S:
                print(f"time cap after {i}; run again to continue")
                break
            s = scorer.score(prose(str(r["text"])))
            fh.write(
                json.dumps(
                    {
                        "key": key(r),
                        "model": r["model"],
                        "kind": r["kind"],
                        "project": r["project"],
                        "words": r["words"],
                        "composite": s["composite"],
                        "z": s["z"],
                    }
                )
                + "\n"
            )
            fh.flush()
    scorer.close()


if __name__ == "__main__":
    main()
