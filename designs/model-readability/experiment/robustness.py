"""Check how much the baseline ranking depends on any single measure.

Reads the scored cells written by score.py and, for the full six-measure
composite and for each leave-one-measure-out composite, records the three
easiest and three hardest baseline models. Writes the counts to JSON so the
page can say which ends of the ranking hold whichever measure is dropped.
"""

from __future__ import annotations

import argparse
import json
import statistics
from collections import Counter
from pathlib import Path
from typing import Any


def composite(cell: dict[str, Any], measures: list[str]) -> float:
    return statistics.mean(cell["z"][m] for m in measures)


def ends(
    cells: list[dict[str, Any]], measures: list[str]
) -> tuple[list[str], list[str]]:
    ranked = sorted(cells, key=lambda c: composite(c, measures))
    return [c["model"] for c in ranked[:3]], [c["model"] for c in ranked[-3:]]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--scores", required=True, help="JSON written by score.py")
    ap.add_argument("--out", required=True)
    args = ap.parse_args()

    data: dict[str, Any] = json.loads(Path(args.scores).read_text(encoding="utf-8"))
    measures: list[str] = data["measures"]
    base = [c for c in data["cells"].values() if c["baseline"]]

    full_top, full_bottom = ends(base, measures)
    variants: dict[str, dict[str, list[str]]] = {}
    top: Counter[str] = Counter()
    bottom: Counter[str] = Counter()
    for dropped in measures:
        kept = [m for m in measures if m != dropped]
        t, b = ends(base, kept)
        variants[dropped] = {"easiest": t, "hardest": b}
        top.update(t)
        bottom.update(b)

    out = {
        "parser": data.get("parser", "unknown"),
        "full": {"easiest": full_top, "hardest": full_bottom},
        "leave_one_out": variants,
        "easiest_counts": dict(top.most_common()),
        "hardest_counts": dict(bottom.most_common()),
        "variants": len(measures),
    }
    Path(args.out).write_text(json.dumps(out, indent=2), encoding="utf-8")
    print(
        json.dumps(
            {k: out[k] for k in ("full", "easiest_counts", "hardest_counts")}, indent=1
        )
    )


if __name__ == "__main__":
    main()
