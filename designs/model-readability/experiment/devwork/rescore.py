"""Rescore every cached arm under candidate SkillOpt reward shapes.

No model calls: reads and judge verdicts come from the caches. A shape is
usable only if (a) the accepted finals outscore every other arm on the test
drafts and (b) the new-brief baseline outscores the step-1 skill on the
validation drafts, since step 1 retreated to keeping everything.

    python rescore.py
"""

from __future__ import annotations

import json
import re
import statistics as st
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from arms import EFFORT, MODEL, RUNS, coverage, gold, passage_of, picked, result_text  # noqa: E402

FLOOR = 0.76
CUT_OK, CUT_ZERO = 0.3, 0.6


def cut_of(size: str) -> float:
    before, after = (int(n) for n in re.findall(r"\d+", size)[:2])
    return 1 - after / before if before else 0.0


def stats(reads: list[dict[str, Any]], owner: float) -> dict[str, float]:
    good = [r for r in reads if "error" not in r]
    cut = st.mean(cut_of(r["size"]) for r in good) if good else 1.0
    return {
        "pass": st.mean(bool(r["passed"]) for r in good) if good else 0.0,
        "short": min(1.0, max(0.0, (CUT_ZERO - cut) / (CUT_ZERO - CUT_OK))),
        "owner": owner,
    }


def load(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def test_arms() -> dict[str, list[dict[str, float]]]:
    arms: dict[str, list[dict[str, float]]] = {}
    for case in picked():
        claims = gold(case)
        rdir = RUNS / "reader" / case["id"]
        for arm in ("accepted", "wanted1", "wanted2", "blind1", "blind2", "blind3"):
            reads = [load(p) for p in sorted(rdir.glob(f"{arm}__r*.json"))]
            jdir = RUNS / "judge" / case["id"] / arm
            if not reads or not jdir.exists():
                continue
            text = (
                case["accepted"]
                if arm == "accepted"
                else str(
                    load(RUNS / "reader" / case["id"] / f"draft__r{arm[-1]}.json")[
                        "wanted"
                    ]
                )
                if arm.startswith("wanted")
                else passage_of(
                    result_text(
                        RUNS
                        / "blind"
                        / case["id"]
                        / "write"
                        / f"{MODEL}__{EFFORT}__s{arm[-1]}.json"
                    )
                    or ""
                )
                or ""
            )
            cov = coverage(claims, text, jdir)
            arms.setdefault(arm.rstrip("123"), []).append(stats(reads, cov["owner"]))
    return arms


def val_run(root: Path) -> list[dict[str, float]]:
    items = {
        c["id"]: c
        for c in json.loads(
            (HERE / "data_split" / "val" / "items.json").read_text(encoding="utf-8")
        )
    }
    rows: list[dict[str, float]] = []
    for task in sorted(p for p in root.iterdir() if p.is_dir()):
        reply_file = task / "calls" / "write" / f"{MODEL}__{EFFORT}__s1.json"
        reply = result_text(reply_file) if reply_file.exists() else None
        passage = passage_of(reply) if reply else None
        if passage is None:
            rows.append({"pass": 0.0, "short": 0.0, "owner": 0.0})
            continue
        cov = coverage(gold(items[task.name]), passage, task / "judge")
        rows.append(
            stats(
                [load(p) for p in sorted((task / "reads").glob("*.json"))], cov["owner"]
            )
        )
    return rows


def shapes() -> dict[str, Callable[[dict[str, float]], float]]:
    def ramp(top: float) -> Callable[[dict[str, float]], float]:
        return lambda r: (
            min(1.0, max(0.0, (r["owner"] - 0.6) / (top - 0.6)))
            * (0.7 * r["pass"] + 0.3 * r["short"])
        )

    def penalty(lam: float) -> Callable[[dict[str, float]], float]:
        return lambda r: max(
            0.0, 0.7 * r["pass"] + 0.3 * r["short"] - lam * max(0.0, FLOOR - r["owner"])
        )

    return {
        "ramp to 0.80 (used)": ramp(0.8),
        "ramp to 0.76": ramp(0.76),
        "penalty x1": penalty(1),
        "penalty x2": penalty(2),
        "penalty x3": penalty(3),
        "penalty x5": penalty(5),
    }


def main() -> None:
    groups = {f"test {k}": v for k, v in test_arms().items()}
    groups["val keep-all brief"] = val_run(
        HERE
        / "runs"
        / "skillopt_brief_keep_all"
        / "selection_eval_baseline"
        / "predictions"
    )
    groups["val new brief"] = val_run(
        HERE / "out" / "selection_eval_baseline" / "predictions"
    )
    groups["val step 1"] = val_run(
        HERE / "out" / "steps" / "step_0001" / "selection_eval" / "predictions"
    )
    print(
        f"{'group':22} {'n':>3} {'pass':>5} {'short':>5} {'owner':>5}  "
        + "  ".join(f"{s[:12]:>12}" for s in shapes())
    )
    for name, rows in groups.items():
        means = {k: st.mean(r[k] for r in rows) for k in ("pass", "short", "owner")}
        scores = [st.mean(f(r) for r in rows) for f in shapes().values()]
        print(
            f"{name:22} {len(rows):>3} {means['pass']:5.2f} {means['short']:5.2f} {means['owner']:5.2f}  "
            + "  ".join(f"{s:12.3f}" for s in scores)
        )


if __name__ == "__main__":
    main()
