"""Does the composite see what the readability gate fixes?

For every gate-rejected draft in data/cases.jsonl, scores the draft and the
final message the gate then accepted, and reports the paired difference.

Two scales: the study's own (fit on 15 models' entanglement answers) and one
refit on development messages (data/scored.jsonl, a sample of real end-of-turn
messages). The refit stats are saved to data/dev_stats.json for later scripts.
"""

from __future__ import annotations

import json
import re
import statistics as st
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "skillopt"))
import settings  # noqa: E402
from readability_client import ReadabilityClient  # noqa: E402

FENCE = re.compile(r"^```.*?^```", re.S | re.M)


def dev_stats() -> dict[str, Any]:
    base = json.loads(Path(settings.STATS).read_text(encoding="utf-8"))
    ms: list[str] = base["measures"]
    rows = [
        json.loads(x)
        for x in (HERE / "data" / "scored.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    rates = [{m: r["z"][m] * base["sd"][m] + base["mu"][m] for m in ms} for r in rows]
    stats = {
        "measures": ms,
        "base_mu": base["mu"],
        "base_sd": base["sd"],
        "mu": {m: st.mean(r[m] for r in rates) for m in ms},
        "sd": {m: st.pstdev([r[m] for r in rates]) for m in ms},
        "n": len(rows),
    }
    (HERE / "data" / "dev_stats.json").write_text(
        json.dumps(stats, indent=1), encoding="utf-8"
    )
    return stats


def dev_composite(z: dict[str, float], s: dict[str, Any]) -> float:
    return st.mean(
        (z[m] * s["base_sd"][m] + s["base_mu"][m] - s["mu"][m]) / s["sd"][m]
        for m in s["measures"]
    )


def main() -> None:
    s = dev_stats()
    cases = [
        json.loads(x)
        for x in (HERE / "data" / "cases.jsonl")
        .read_text(encoding="utf-8")
        .splitlines()
    ]
    scorer = ReadabilityClient(
        settings.SCORER_PYTHON,
        settings.SCORER_PYTHONPATH,
        settings.STATS,
        settings.NLTK_DIR,
    )
    base_d: list[float] = []
    dev_d: list[float] = []
    for c in cases:
        a = scorer.score(FENCE.sub("\n", c["draft"]))
        b = scorer.score(FENCE.sub("\n", c["accepted"]))
        base_d.append(float(b["composite"]) - float(a["composite"]))
        dev_d.append(dev_composite(b["z"], s) - dev_composite(a["z"], s))
    scorer.close()
    n = len(dev_d)
    for name, d in (("study scale", base_d), ("dev scale", dev_d)):
        se = st.pstdev(d) / n**0.5
        print(
            f"{name}: accepted minus draft mean {st.mean(d):+.2f} (se {se:.2f}), "
            f"easier in {sum(x < 0 for x in d)}/{n} pairs"
        )
    print(
        f"dev scale: one message-to-message sd of the composite is "
        f"{st.pstdev([dev_composite(json.loads(x)['z'], s) for x in (HERE / 'data' / 'scored.jsonl').read_text(encoding='utf-8').splitlines()]):.2f}"
    )


if __name__ == "__main__":
    main()
