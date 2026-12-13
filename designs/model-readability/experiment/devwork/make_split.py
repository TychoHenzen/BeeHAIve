"""Split the gate-rejected drafts into SkillOpt's train, validation and test sets.

Test is the 12 picked cases (data/picked.json), whose baseline arms are
already measured. Train and validation come from the other drafts the owner's
own message started, so the request is the question being answered.

Writes data_split/{train,val,test}/items.json (private transcript text,
ignored by git).
"""

from __future__ import annotations

import json
import random
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
OUT = HERE / "data_split"
TRAIN, VAL = 12, 10
SEED = 20261126


def item(case: dict[str, Any]) -> dict[str, Any]:
    # task_type groups trajectories for SkillOpt's analysts: the project.
    return {
        **case,
        "task_type": case["project"].split("-")[-1] or "dev",
        "question": case["request"],
    }


def main() -> None:
    picked = json.loads((HERE / "data" / "picked.json").read_text(encoding="utf-8"))
    test_ids = {c["id"] for c in picked}
    cases = [
        json.loads(x)
        for x in (HERE / "data" / "cases.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    pool = [
        c
        for c in cases
        if c["id"] not in test_ids and c["request"] and not c["by_event"]
    ]
    rng = random.Random(SEED)
    rng.shuffle(pool)
    if len(pool) < TRAIN + VAL:
        raise SystemExit(f"only {len(pool)} usable drafts")
    split = {"train": pool[:TRAIN], "val": pool[TRAIN : TRAIN + VAL], "test": picked}
    for name, rows in split.items():
        (OUT / name).mkdir(parents=True, exist_ok=True)
        (OUT / name / "items.json").write_text(
            json.dumps([item(c) for c in rows], indent=1), encoding="utf-8"
        )
        print(name, len(rows), sorted({c["project"][-12:] for c in rows}))


if __name__ == "__main__":
    main()
