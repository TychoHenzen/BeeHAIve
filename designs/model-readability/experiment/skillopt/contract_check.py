"""Does the writer inherit the contract's density?

Scores three texts per validation item on the readability composite: the
source passage, the claim sentences of the extractor's contract (strength and
proof notes stripped), and the baseline rewrite. If the claim sentences
already read near the rewrite, the writer is transcribing them.

Run with the SkillOpt venv's Python.
"""

from __future__ import annotations

import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import settings  # noqa: E402
from readability_client import ReadabilityClient  # noqa: E402

PRED = HERE / "out" / "selection_eval_baseline" / "predictions"
NOTE = re.compile(r"\s*(Strength|Proof|Exception|Exceptions):.*$")


def claim_text(contract: str) -> str:
    body = contract.split("### REQUIRED", 1)[-1]
    sentences: list[str] = []
    for line in body.splitlines():
        if line.startswith("- "):
            sentences.append(NOTE.sub("", line[2:]).strip())
    return " ".join(s for s in sentences if s)


def main() -> None:
    scorer = ReadabilityClient(
        settings.SCORER_PYTHON,
        settings.SCORER_PYTHONPATH,
        settings.STATS,
        settings.NLTK_DIR,
    )
    rows: list[tuple[float, float, float]] = []
    for conv in sorted(PRED.glob("*/conversation.json")):
        c = json.loads(conv.read_text(encoding="utf-8"))
        source = c[0]["content"].split("\n\n", 1)[1]
        claims = claim_text(c[1]["content"])
        passage = re.search(r"<passage>\s*(.*?)\s*</passage>", c[2]["content"], re.S)
        if not passage:
            continue
        s, k, p = (
            float(scorer.score(t)["composite"])
            for t in (source, claims, passage.group(1))
        )
        rows.append((s, k, p))
        print(
            f"{conv.parent.name[:16]}  source {s:+.2f}  claims {k:+.2f}  rewrite {p:+.2f}"
        )
    n = len(rows)
    print(
        "means  source {:+.2f}  claims {:+.2f}  rewrite {:+.2f}".format(
            *(sum(r[i] for r in rows) / n for i in range(3))
        )
    )
    scorer.close()


if __name__ == "__main__":
    main()
