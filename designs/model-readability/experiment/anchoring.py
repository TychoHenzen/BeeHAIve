"""How closely does a rewrite track its source? Self-anchoring check.

Compares the Sonnet 4.5 rephrase with the Sonnet 5.5 answer it was given, and
uses independent answers to the same question as a control: five Sonnet 4.5
answers written from scratch and five other Sonnet 5.5 answers. A rewrite that
anchors on its source keeps the source's paragraphs, sentence order and words
far beyond what two independent answers to one question share.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

# ASSUMPTION: a small hand stoplist is enough here; the comparison is relative
# (rephrase against controls), so any bias hits every text the same way.
STOP = set(
    [
        "about",
        "after",
        "again",
        "also",
        "although",
        "because",
        "before",
        "being",
        "between",
        "both",
        "could",
        "does",
        "doing",
        "each",
        "either",
        "even",
        "every",
        "from",
        "have",
        "having",
        "here",
        "into",
        "itself",
        "just",
        "like",
        "made",
        "make",
        "more",
        "most",
        "much",
        "must",
        "never",
        "only",
        "other",
        "over",
        "same",
        "should",
        "since",
        "some",
        "such",
        "than",
        "that",
        "their",
        "them",
        "then",
        "there",
        "these",
        "they",
        "this",
        "those",
        "through",
        "very",
        "what",
        "when",
        "where",
        "whether",
        "which",
        "while",
        "will",
        "with",
        "would",
        "your",
        "you're",
        "it's",
        "that's",
    ]
)


def paragraphs(text: str) -> list[str]:
    return [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]


def sentences(par: str) -> list[str]:
    return [s for s in re.split(r"(?<=[.!?])\s+", par) if s]


def words(text: str) -> set[str]:
    return {
        w for w in re.findall(r"[a-z]+", text.lower()) if len(w) > 3 and w not in STOP
    }


def overlap(a: set[str], b: set[str]) -> float:
    return len(a & b) / (len(a) or 1)


def alignment(source: str, rewrite: str) -> tuple[float, float]:
    """Return (monotonic share, mean best overlap) of rewrite sentences against source."""
    src = [words(s) for p in paragraphs(source) for s in sentences(p)]
    best: list[int] = []
    scores: list[float] = []
    for s in (s for p in paragraphs(rewrite) for s in sentences(p)):
        w = words(s)
        ranked = sorted(range(len(src)), key=lambda i: overlap(w, src[i]), reverse=True)
        best.append(ranked[0])
        scores.append(overlap(w, src[ranked[0]]))
    steps = list(zip(best, best[1:], strict=False))
    mono = sum(1 for a, b in steps if b >= a) / (len(steps) or 1)
    return mono, sum(scores) / (len(scores) or 1)


def shape(text: str) -> list[int]:
    return [len(sentences(p)) for p in paragraphs(text)]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--source", required=True)
    ap.add_argument("--rewrite", required=True)
    ap.add_argument("--controls", nargs="+", required=True, help="independent answers")
    args = ap.parse_args()

    def load(path: str) -> str:
        return str(json.loads(Path(path).read_text(encoding="utf-8"))["result_text"])

    source, rewrite = load(args.source), load(args.rewrite)

    def row(name: str, text: str) -> dict[str, object]:
        mono, sent = alignment(source, text)
        return {
            "text": name,
            "shape": shape(text),
            "vocab_shared": round(overlap(words(text), words(source)), 2),
            "order_kept": round(mono, 2),
            "sentence_match": round(sent, 2),
        }

    rows = [{"text": "source", "shape": shape(source)}, row("rephrase", rewrite)]
    rows += [row(Path(p).stem, load(p)) for p in args.controls]
    for r in rows:
        print(json.dumps(r))


if __name__ == "__main__":
    main()
