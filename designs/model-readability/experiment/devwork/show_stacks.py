"""Print the noun stacks score.py counts in given texts, to see what drives
the "stacked" measure. Reads a JSON list of strings from argv[1]; run with the
scorer's Python (settings.SCORER_PYTHON, PYTHONPATH as settings.SCORER_PYTHONPATH).

    python show_stacks.py texts.json
"""

from __future__ import annotations

import collections
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
import spacy  # noqa: E402
from score import stacked_compound, to_blocks  # noqa: E402


def span_of(tok: object) -> str:
    sub = [t for t in tok.subtree if t.dep_ == "compound" or t is tok]  # type: ignore[attr-defined]
    return " ".join(t.text for t in sorted(sub, key=lambda t: t.i))


def main() -> None:
    texts = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
    nlp = spacy.load("en_core_web_trf")
    found: collections.Counter[str] = collections.Counter()
    words = 0
    for text in texts:
        for block in to_blocks(text):
            doc = nlp(block)
            words += sum(1 for t in doc if not t.is_punct and not t.is_space)
            for tok in doc:
                if stacked_compound(tok):
                    found[span_of(tok)] += 1
    print(
        f"{sum(found.values())} stacks in {words} words ({1000 * sum(found.values()) / max(1, words):.1f} per 1000)"
    )
    for span, n in found.most_common(40):
        print(f"{n:3d}  {span}")


if __name__ == "__main__":
    main()
