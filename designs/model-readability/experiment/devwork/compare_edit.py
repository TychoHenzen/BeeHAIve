"""How far each arm moves away from the rejected draft.

Word overlap with the draft (difflib ratio over word lists, 1.0 = same words in
the same order) and length, for the session's own fixed message (the gate's
current rewrite loop) and the trained blind rewrite. Reads cached results only.

    python compare_edit.py
"""

from __future__ import annotations

import difflib
import statistics as st
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from arms import RUNS, texts  # noqa: E402
from reader import picked  # noqa: E402
from skill_rollout import MODEL, passage_of, result_text  # noqa: E402

EFFORT_DIR = "none"


def overlap(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a.split(), b.split(), autojunk=False).ratio()


def main() -> None:
    acc_sim, acc_len, best_sim, best_len = [], [], [], []
    want_sim, want_len = [], []
    for case in picked():
        draft, accepted = case["draft"], case["accepted"]
        dw = len(draft.split())
        for arm, text in texts(case).items():
            if arm.startswith("wanted"):
                want_sim.append(overlap(draft, text))
                want_len.append(len(text.split()) / dw)
        acc_sim.append(overlap(draft, accepted))
        acc_len.append(len(accepted.split()) / dw)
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
                best_sim.append(overlap(draft, passage))
                best_len.append(len(passage.split()) / dw)
        print(
            f"{case['id']}  draft {dw:4d}w  accepted overlap {acc_sim[-1]:.2f} len {acc_len[-1]:.2f}"
        )
    print(
        f"ACCEPTED  overlap {st.mean(acc_sim):.2f}  length {st.mean(acc_len):.2f} x draft  (n={len(acc_sim)})"
    )
    print(
        f"BLIND     overlap {st.mean(best_sim):.2f}  length {st.mean(best_len):.2f} x draft  (n={len(best_sim)})"
    )
    print(
        f"WANTED    overlap {st.mean(want_sim):.2f}  length {st.mean(want_len):.2f} x draft  (n={len(want_sim)})"
    )


if __name__ == "__main__":
    main()
