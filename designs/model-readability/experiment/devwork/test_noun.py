"""Test a writer rule against noun stacks on the 12 held-out drafts.

The skill is the trained one (out/best_skill.md) with noun_rule.md inserted
before the writer's "## Writing bounds". The extractor is unchanged, so its
cached contracts from runs/best are reused and only the writer runs again.
Each rewrite gets the readability composite (score.py scale, lower is easier,
target -1) and the owner-points judge. The trained skill without the rule is
scored the same way from its cache, as the paired control.

    python test_noun.py
"""

from __future__ import annotations

import concurrent.futures as cf
import shutil
import statistics as st
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "skillopt"))
import settings  # noqa: E402
from arms import RUNS, coverage, gold, rewrite  # noqa: E402
from readability_client import ReadabilityClient  # noqa: E402
from reader import picked  # noqa: E402
from skill_rollout import MODEL, passage_of, result_text  # noqa: E402

BEST = HERE / "out" / "best_skill.md"
RULE = HERE / "noun_rule.md"
ANCHOR = "## Writing bounds"
SAMPLES = (1, 2)
EFFORT_DIR = "none"


def noun_skill() -> str:
    best = BEST.read_text(encoding="utf-8")
    if best.count(ANCHOR) != 1:
        raise ValueError(f"expected one {ANCHOR!r} in {BEST}")
    return best.replace(ANCHOR, RULE.read_text(encoding="utf-8") + ANCHOR)


def seed_contracts(case_id: str) -> None:
    """Copy the trained extractor's cached contracts; the extractor did not change."""
    src, dst = RUNS / "best" / case_id / "extract", RUNS / "noun" / case_id / "extract"
    dst.mkdir(parents=True, exist_ok=True)
    for s in SAMPLES:
        name = f"{MODEL}__{EFFORT_DIR}__s{s}.json"
        if not (dst / name).exists():
            shutil.copy2(src / name, dst / name)


def best_passage(case_id: str, s: int) -> str | None:
    path = RUNS / "best" / case_id / "write" / f"{MODEL}__{EFFORT_DIR}__s{s}.json"
    reply = result_text(path) if path.exists() else None
    return passage_of(reply) if reply else None


def one(case: dict[str, Any], s: int, skill: str) -> dict[str, Any]:
    base = RUNS / "noun" / case["id"]
    passage = rewrite(skill, case, s, base)["passage"]
    if passage is None:
        return {"case": case["id"], "s": s, "passage": None, "owner": 0.0}
    cov = coverage(gold(case), passage, base / f"judge{s}")
    return {
        "case": case["id"],
        "s": s,
        "passage": passage,
        "owner": float(cov["owner"]),
    }


def best_owner(case: dict[str, Any], s: int) -> float | None:
    """The control's owner score, from the judge cache test_best.py wrote."""
    passage = best_passage(case["id"], s)
    if passage is None:
        return None
    return float(
        coverage(gold(case), passage, RUNS / "best" / case["id"] / f"judge{s}")["owner"]
    )


def main() -> None:
    skill = noun_skill()
    cases = picked()
    for case in cases:
        seed_contracts(case["id"])
    with cf.ThreadPoolExecutor(12) as pool:
        rows = list(
            pool.map(
                lambda j: one(j[0], j[1], skill),
                [(c, s) for c in cases for s in SAMPLES],
            )
        )
        control = list(
            pool.map(
                lambda j: (j, best_owner(j[0], j[1])),
                [(c, s) for c in cases for s in SAMPLES],
            )
        )
    scorer = ReadabilityClient(
        settings.SCORER_PYTHON,
        settings.SCORER_PYTHONPATH,
        settings.STATS,
        settings.NLTK_DIR,
    )
    try:

        def summary(
            name: str, texts: list[str], owners: list[float], drafts: list[str]
        ) -> None:
            scores = [scorer.score(t) for t in texts]
            comp = [float(x["composite"]) for x in scores]
            stacked = st.mean(float(x["z"]["stacked"]) for x in scores)
            inanimate = st.mean(float(x["z"]["inanimate"]) for x in scores)
            length = st.mean(
                len(t.split()) / len(d.split())
                for t, d in zip(texts, drafts, strict=False)
            )
            print(
                f"{name:8s} composite {st.mean(comp):+.2f} (median {st.median(comp):+.2f})  "
                f"stacked {stacked:+.1f}  inanimate {inanimate:+.1f}  "
                f"owner {st.mean(owners):.2f}  owner>=0.76 {sum(o >= 0.76 for o in owners)}/{len(owners)}  "
                f"length {length:.2f} x draft  n={len(texts)}"
            )

        draft_of = {c["id"]: c["draft"] for c in cases}
        good = [r for r in rows if r["passage"]]
        print(f"noun rule: {len(good)}/{len(rows)} rewrites returned")
        summary(
            "noun",
            [r["passage"] for r in good],
            [r["owner"] for r in good],
            [draft_of[r["case"]] for r in good],
        )
        ctrl = [(j, o) for j, o in control if o is not None]
        summary(
            "trained",
            [best_passage(j[0]["id"], j[1]) or "" for j, _ in ctrl],
            [o for _, o in ctrl],
            [j[0]["draft"] for j, _ in ctrl],
        )
    finally:
        scorer.close()


if __name__ == "__main__":
    main()
