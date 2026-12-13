"""Test the skill SkillOpt picked (out/best_skill.md) on the 12 held-out drafts.

Two rewrites per draft, three gate reads per rewrite, owner points judged as
for every other arm. Results are cached under runs/best/<case>/; the summary
compares with the arms already measured on the same drafts.

    python test_best.py
"""

from __future__ import annotations

import concurrent.futures as cf
import statistics as st
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from arms import RUNS, coverage, gold, picked, rewrite  # noqa: E402
from reader import read  # noqa: E402

SKILL = HERE / "out" / "best_skill.md"
SAMPLES = (1, 2)
READS = (1, 2, 3)


def one(case: dict[str, Any], sample: int, skill: str) -> dict[str, Any]:
    base = RUNS / "best" / case["id"]
    res = rewrite(skill, case, sample, base)
    passage = res["passage"]
    if passage is None:
        return {
            "case": case["id"],
            "sample": sample,
            "passes": [False] * len(READS),
            "owner": 0.0,
            "words": 0,
            "note": "no rewrite",
        }
    with cf.ThreadPoolExecutor(len(READS) + 1) as pool:
        reads_f = [
            pool.submit(read, case, f"best{sample}", passage, k, base / "reads")
            for k in READS
        ]
        cov_f = pool.submit(coverage, gold(case), passage, base / f"judge{sample}")
        reads = [f.result() for f in reads_f]
        cov = cov_f.result()
    good = [r for r in reads if "error" not in r]
    return {
        "case": case["id"],
        "sample": sample,
        "passes": [bool(r["passed"]) for r in good],
        "owner": float(cov["owner"]),
        "words": len(passage.split()),
        "draft_words": len(case["draft"].split()),
        "note": "; ".join(sorted({r["reason"] for r in good if not r["passed"]})),
    }


def main() -> None:
    skill = SKILL.read_text(encoding="utf-8")
    jobs = [(c, s) for c in picked() for s in SAMPLES]
    with cf.ThreadPoolExecutor(12) as pool:
        rows = list(pool.map(lambda j: one(j[0], j[1], skill), jobs))
    for r in rows:
        print(
            f"{r['case']} s{r['sample']}  pass {sum(r['passes'])}/{len(r['passes'])}  "
            f"owner {r['owner']:.2f}  words {r.get('draft_words', 0)}->{r['words']}  {r['note']}"
        )
    reads = [p for r in rows for p in r["passes"]]
    print(
        f"BEST  pass {sum(reads)}/{len(reads)} = {sum(reads) / len(reads):.0%}  "
        f"owner mean {st.mean(r['owner'] for r in rows):.2f}  "
        f"words {st.mean(r['words'] / r['draft_words'] for r in rows if r['words']):.2f} x draft"
    )


if __name__ == "__main__":
    main()
