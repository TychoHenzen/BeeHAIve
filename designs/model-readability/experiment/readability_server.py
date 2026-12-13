"""Score texts with the study's readability composite, one JSON line at a time.

Loads the transformer parser once, then reads {"text": ...} lines on stdin
and writes {"composite", "z", "words", "sentences"} lines on stdout. The
composite uses the 15-model baseline's means, spreads and dependency-length
weights from a score.py results file, so every number lands on the same
scale as the one-page design: zero is the 15-model average, lower is easier.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
from pathlib import Path
from typing import Any

import spacy
from score import MEASURES, load_wordnet, rates, score_response


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--stats", required=True, help="score.py results file with mu, sd, weights"
    )
    ap.add_argument("--nltk", required=True)
    ap.add_argument("--parser", default="en_core_web_trf")
    args = ap.parse_args()
    stats = json.loads(Path(args.stats).read_text(encoding="utf-8"))
    mu: dict[str, float] = stats["mu"]
    sd: dict[str, float] = stats["sd"]
    weights: list[float] = stats["weights"]
    wn = load_wordnet(args.nltk)
    nlp = spacy.load(args.parser)
    caches: dict[str, Any] = {"den": {}, "noun": {}, "verb": {}}
    print(json.dumps({"ready": True}), flush=True)
    for line in sys.stdin:
        if not line.strip():
            continue
        text = str(json.loads(line)["text"])
        scored = score_response(text, nlp, wn, caches)
        r = rates(scored["sents"], weights)
        z = {m: (r[m] - mu[m]) / sd[m] for m in MEASURES}
        print(
            json.dumps(
                {
                    "composite": statistics.mean(z.values()),
                    "z": z,
                    "rates": r,
                    "words": scored["words"],
                    "sentences": scored["sentences"],
                }
            ),
            flush=True,
        )


if __name__ == "__main__":
    main()
