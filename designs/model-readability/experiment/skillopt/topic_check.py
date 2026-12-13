"""How far apart are Sonnet 5.5 and Sonnet 4.5 on the same test questions?

Scores each test question's Sonnet 5.5 source answer and its Sonnet 4.5
reference answers (data/test_refs.json). The gap between them is the
topic-matched size of the readability difference the owner wants a rewrite
to close.

Run with the SkillOpt venv's Python.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import settings  # noqa: E402
from readability_client import ReadabilityClient  # noqa: E402


def main() -> None:
    refs: dict[str, list[str]] = json.loads(
        (HERE / "data" / "test_refs.json").read_text(encoding="utf-8")
    )
    items: list[dict[str, Any]] = json.loads(
        (HERE / "data" / "test" / "items.json").read_text(encoding="utf-8")
    )
    sources = {str(i["qid"]): str(i["source"]) for i in items}
    scorer = ReadabilityClient(
        settings.SCORER_PYTHON,
        settings.SCORER_PYTHONPATH,
        settings.STATS,
        settings.NLTK_DIR,
    )
    gaps: list[float] = []
    for qid, paths in sorted(refs.items()):
        src = float(scorer.score(sources[qid])["composite"])
        ref = [
            float(
                scorer.score(
                    str(json.loads(Path(p).read_text(encoding="utf-8"))["result_text"])
                )["composite"]
            )
            for p in paths
        ]
        mean_ref = sum(ref) / len(ref)
        gaps.append(src - mean_ref)
        print(
            f"{qid}  sonnet-5.5 {src:+.2f}  sonnet-4.5 {mean_ref:+.2f} ({', '.join(f'{x:+.2f}' for x in ref)})"
        )
    print(f"mean gap 5.5 minus 4.5: {sum(gaps) / len(gaps):+.2f}")
    scorer.close()


if __name__ == "__main__":
    main()
