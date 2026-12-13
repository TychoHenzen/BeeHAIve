"""Score every arm of the 12 held-out drafts on the study's readability scale.

The scale is the composite from score.py (Clark, Martin & Mahowald measures,
z-scored against the 15-model baseline): zero is the model average, lower is
easier, Sonnet 4.5's own writing sits near -1. No model calls; cached texts only.

Arms: the rejected draft, the session's own fixed message (what the gate's
rewrite loop produced), the gate reader's own draft (WANTED), and the trained
blind rewrite.

    python score_arms.py
"""

from __future__ import annotations

import statistics as st
import sys
from collections import defaultdict
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "skillopt"))
import settings  # noqa: E402
from arms import RUNS, texts  # noqa: E402
from readability_client import ReadabilityClient  # noqa: E402
from reader import picked  # noqa: E402
from skill_rollout import MODEL, passage_of, result_text  # noqa: E402

EFFORT_DIR = "none"


def arm_texts() -> dict[str, list[str]]:
    out: dict[str, list[str]] = defaultdict(list)
    for case in picked():
        for arm, text in texts(case).items():
            if arm in ("draft", "accepted") or arm.startswith("wanted"):
                out[arm.rstrip("0123456789")].append(text)
        for s in (1, 2):
            path = (
                RUNS
                / "best"
                / case["id"]
                / "write"
                / f"{MODEL}__{EFFORT_DIR}__s{s}.json"
            )
            reply = result_text(path) if path.exists() else None
            passage = passage_of(reply) if reply else None
            if passage:
                out["trained"].append(passage)
    return out


def main() -> None:
    scorer = ReadabilityClient(
        settings.SCORER_PYTHON,
        settings.SCORER_PYTHONPATH,
        settings.STATS,
        settings.NLTK_DIR,
    )
    try:
        for arm, items in arm_texts().items():
            scores = [scorer.score(t) for t in items]
            comp = [float(s["composite"]) for s in scores]
            sent_len = sum(s["words"] for s in scores) / max(
                1, sum(s["sentences"] for s in scores)
            )
            print(
                f"{arm:9s} composite {st.mean(comp):+.2f}  (median {st.median(comp):+.2f}, n={len(comp)})"
                f"  words/sentence {sent_len:.1f}"
            )
            print(
                "          "
                + "  ".join(
                    f"{m} {st.mean(float(s['z'][m]) for s in scores):+.1f}"
                    for m in scores[0]["z"]
                )
            )
    finally:
        scorer.close()


if __name__ == "__main__":
    main()
