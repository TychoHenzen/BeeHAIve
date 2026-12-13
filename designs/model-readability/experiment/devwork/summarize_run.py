"""Summarize the scored rollouts in a SkillOpt predictions folder.

Reads the cached gate reads and judge verdicts that devrewrite_env left in
each task folder; makes no new model calls when the caches are complete.

    python summarize_run.py out/selection_eval_baseline/predictions
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from arms import EFFORT, MODEL, coverage, gold, passage_of, result_text  # noqa: E402


def items() -> dict[str, dict[str, object]]:
    out: dict[str, dict[str, object]] = {}
    for split in ("train", "val", "test"):
        for c in json.loads(
            (HERE / "data_split" / split / "items.json").read_text(encoding="utf-8")
        ):
            out[c["id"]] = c
    return out


def main() -> None:
    root = Path(sys.argv[1])
    cases = items()
    reads_all, owners = [], []
    for task in sorted(p for p in root.iterdir() if p.is_dir()):
        case = cases.get(task.name)
        reads = [
            json.loads(p.read_text(encoding="utf-8"))
            for p in sorted((task / "reads").glob("*.json"))
        ]
        reply_file = task / "calls" / "write" / f"{MODEL}__{EFFORT}__s1.json"
        reply = result_text(reply_file) if reply_file.exists() else None
        passage = passage_of(reply) if reply else None
        if case is None or passage is None:
            print(task.name, "no rewrite")
            continue
        cov = coverage(gold(case), passage, task / "judge")
        passed = [bool(r["passed"]) for r in reads]
        reasons = sorted({r["reason"] for r in reads if not r["passed"]})
        reads_all += passed
        owners.append(cov["owner"])
        print(
            f"{task.name}  pass {sum(passed)}/{len(passed)}  owner {cov['owner']:.2f}  "
            f"words {len(case['draft'].split())}->{len(passage.split())}  {'; '.join(reasons)}"
        )
    if reads_all:
        print(
            f"ALL  pass {sum(reads_all)}/{len(reads_all)} = {sum(reads_all) / len(reads_all):.0%}  "
            f"owner mean {sum(owners) / len(owners):.2f}"
        )


if __name__ == "__main__":
    main()
