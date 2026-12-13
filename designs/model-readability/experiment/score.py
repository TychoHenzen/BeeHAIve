"""Score model explanations with the linguistic difficulty measures of
Clark, Martin & Mahowald, "Why is AI-generated language so hard to
understand?" (arXiv:2610.29162v1).

Measures (per 1,000 words unless noted):
  orc_overt     object relative clauses with an overt relativizer
  orc_reduced   object relative clauses without one ("the result you get")
  stacked       noun compounds of three or more nouns
  deplen        dependency length, directly standardized over length bins
  denominal     verbs whose lemma is mostly used as a noun     (APPROXIMATE)
  inanimate     inanimate subject + animate-typical verb       (APPROXIMATE)

Deviations from the paper, all deliberate and reported on the design page:
  * parser en_core_web_sm, not en_core_web_trf; sentences split by spaCy,
    not syntok
  * denominal and inanimate use WordNet heuristics, not the paper's
    in-context classifier
  * dependency-length bin weights come from this study's pooled baseline,
    not from Wikipedia
  * no n-gram measures and no round-trip paraphrase baseline; models are
    compared with each other instead
  * the composite (mean z-score over the six measures) is this study's
    ranking device, not the paper's
"""

from __future__ import annotations

import argparse
import importlib
import json
import random
import re
import statistics
import sys
from collections import defaultdict
from pathlib import Path
from typing import Any

import spacy
from spacy.tokens import Doc, Span, Token

MEASURES = ["orc_overt", "orc_reduced", "stacked", "deplen", "denominal", "inanimate"]
BINS = [(1, 5), (6, 10), (11, 15), (16, 20), (21, 30)]
RELATIVIZERS = {"that", "which", "who", "whom", "whose"}
INANIMATE_PRONOUNS = {"it", "this", "that", "these", "those", "which"}
ANIMATE_ROOTS = {
    "person.n.01",
    "animal.n.01",
    "organism.n.01",
    "people.n.01",
    "social_group.n.01",
}
ANIMATE_VERB_LEXNAMES = {
    "verb.cognition",
    "verb.communication",
    "verb.perception",
    "verb.emotion",
}
# ASSUMPTION: verbs that ordinary English uses with inanimate subjects all the
# time ("this means") are not what the paper's classifier flags, so skip them.
INANIMATE_OK_VERBS = {
    "mean",
    "seem",
    "appear",
    "matter",
    "depend",
    "look",
    "sound",
    "feel",
    "smell",
    "taste",
}
# ASSUMPTION: "the moment you measure", "the way they line up" are temporal or
# manner relatives with no object gap, so they do not count as object relatives.
NON_OBJECT_HEADS = {
    "moment",
    "instant",
    "time",
    "way",
    "day",
    "second",
    "minute",
    "year",
    "reason",
    "point",
    "place",
    "extent",
    "sense",
}


def load_wordnet(nltk_dir: str) -> Any:
    # nltk ships no type stubs, so it is loaded as an untyped module.
    nltk: Any = importlib.import_module("nltk")
    nltk.data.path.insert(0, nltk_dir)
    corpus: Any = importlib.import_module("nltk.corpus")
    return corpus.wordnet


# ---------------------------------------------------------------- preprocessing


def to_blocks(text: str) -> list[str]:
    """Markdown to prose blocks. No sentence may cross a block boundary,
    following the paper's Appendix A.5 extraction rules."""
    text = re.sub(r"```.*?```", "\n", text, flags=re.S)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", text)
    text = re.sub(r"https?://\S+", "Xurl", text)
    text = re.sub(r"`[^`]+`", "Xcode", text)
    text = re.sub(r"[←-⇿\U0001F300-\U0001FAFF]", "\n", text)
    blocks: list[str] = []
    para: list[str] = []

    def flush() -> None:
        if para:
            blocks.append(" ".join(para))
            para.clear()

    for raw in text.splitlines():
        line = raw.strip()
        if not line or re.fullmatch(r"[-*_]{3,}", line) or line.startswith("|"):
            flush()
            continue
        if line.startswith("#"):
            flush()
            continue
        bare = re.sub(r"[*_]", "", line).strip()
        if (
            line.startswith(("**", "__"))
            and bare
            and len(bare.split()) <= 12
            and bare[-1] not in ".?!:"
            and re.fullmatch(r"(\*\*|__).*(\*\*|__)", line)
        ):
            flush()  # a bold line used as a heading
            continue
        m = re.match(r"^([-*+]|\d+[.)])\s+(.*)$", line)
        if m:
            flush()
            para.append(m.group(2))
            flush()
            continue
        para.append(line.lstrip("> "))
    flush()
    return [re.sub(r"(\*\*|__|\*|(?<!\w)_|_(?!\w))", "", b) for b in blocks]


# --------------------------------------------------------------------- measures


def words(span: Span | Doc) -> list[Token]:
    return [t for t in span if not t.is_punct and not t.is_space]


def is_orc(tok: Token) -> tuple[bool, bool]:
    """Return (is object relative clause, has overt relativizer)."""
    if tok.dep_ != "relcl":
        return False, False
    kids = list(tok.children)
    if any(k.tag_ == "WRB" for k in kids):  # where/when/why: adverbial relative
        return False, False
    if tok.head.lemma_.lower() in NON_OBJECT_HEADS:
        return False, False
    subj = [k for k in kids if k.dep_ == "nsubj"]
    if not subj or subj[0].lower_ in RELATIVIZERS:
        return False, False  # subject relative or passive
    rel = [
        k
        for k in kids
        if k.lower_ in RELATIVIZERS and k.dep_ in ("dobj", "pobj", "mark")
    ]
    rel += [
        g
        for k in kids
        if k.dep_ == "prep"
        for g in k.children
        if g.lower_ in RELATIVIZERS and g.dep_ == "pobj"
    ]
    if rel:
        return True, True
    if any(k.dep_ == "dobj" for k in kids):
        return False, False  # object slot is filled, so the gap is elsewhere
    return True, False


def stacked_compound(tok: Token) -> bool:
    if tok.pos_ not in ("NOUN", "PROPN") or tok.dep_ == "compound":
        return False
    stack = [tok]
    count = 1
    while stack:
        cur = stack.pop()
        for k in cur.children:
            if k.dep_ == "compound" and k.pos_ in ("NOUN", "PROPN"):
                count += 1
                stack.append(k)
    return count >= 3


def denominal(tok: Token, wn: Any, cache: dict[str, bool]) -> bool:
    if tok.pos_ != "VERB":
        return False
    lemma = tok.lemma_.lower()
    if lemma not in cache:
        n = sum(lem.count() for lem in wn.lemmas(lemma, "n"))
        v = sum(lem.count() for lem in wn.lemmas(lemma, "v"))
        noun_only = bool(wn.synsets(lemma, "n")) and not wn.synsets(lemma, "v")
        # ASSUMPTION: "predominantly a noun" means SemCor noun uses outnumber
        # verb uses four to one. A plain majority flagged ordinary verbs such
        # as "control" and "force".
        cache[lemma] = (n >= 3 and n >= 4 * max(v, 1)) or noun_only
    return cache[lemma]


def animate_noun(lemma: str, wn: Any, cache: dict[str, bool | None]) -> bool | None:
    if lemma not in cache:
        syns = wn.synsets(lemma, "n")
        if not syns:
            cache[lemma] = None
        else:
            roots = {s.name() for path in syns[0].hypernym_paths() for s in path}
            cache[lemma] = bool(roots & ANIMATE_ROOTS)
    return cache[lemma]


def inanimate_animate(
    tok: Token, wn: Any, ncache: dict[str, bool | None], vcache: dict[str, bool]
) -> bool:
    if tok.pos_ != "VERB":
        return False
    lemma = tok.lemma_.lower()
    if lemma in INANIMATE_OK_VERBS or any(k.dep_ == "prt" for k in tok.children):
        return False  # phrasal verbs ("shows up") change the verb's meaning
    subj = [k for k in tok.children if k.dep_ == "nsubj"]
    if not subj:
        return False
    s = subj[0]
    if s.pos_ == "PRON":
        if s.lower_ not in INANIMATE_PRONOUNS:
            return False
    elif s.pos_ == "NOUN":
        if animate_noun(s.lemma_.lower(), wn, ncache) is not False:
            return False
    else:
        return False  # proper names such as Alice and Bob are animate
    if lemma not in vcache:
        syns = wn.synsets(lemma, "v")
        vcache[lemma] = bool(syns) and syns[0].lexname() in ANIMATE_VERB_LEXNAMES
    return vcache[lemma]


def sentence_arcs(sent: Span) -> tuple[int, list[int]]:
    ws = words(sent)
    pos = {t.i: n for n, t in enumerate(ws)}
    arcs = [
        abs(pos[t.i] - pos[t.head.i])
        for t in ws
        if t.dep_ != "ROOT" and t.head.i in pos and t.head.i != t.i
    ]
    return len(ws), arcs


def bin_of(n: int) -> int | None:
    for b, (lo, hi) in enumerate(BINS):
        if lo <= n <= hi:
            return b
    return None


def score_response(
    text: str, nlp: Any, wn: Any, caches: dict[str, Any]
) -> dict[str, Any]:
    blocks = to_blocks(text)
    counts: dict[str, int] = defaultdict(int)
    sents: list[dict[str, Any]] = []
    n_words = 0
    for doc in nlp.pipe(blocks):
        for sent in doc.sents:
            n, arcs = sentence_arcs(sent)
            if n == 0:
                continue
            n_words += n
            s_counts: dict[str, int] = defaultdict(int)
            for tok in sent:
                orc, overt = is_orc(tok)
                if orc:
                    s_counts["orc_overt" if overt else "orc_reduced"] += 1
                if stacked_compound(tok):
                    s_counts["stacked"] += 1
                if denominal(tok, wn, caches["den"]):
                    s_counts["denominal"] += 1
                if inanimate_animate(tok, wn, caches["noun"], caches["verb"]):
                    s_counts["inanimate"] += 1
            for k, v in s_counts.items():
                counts[k] += v
            sents.append(
                {"n": n, "bin": bin_of(n), "arcs": arcs, "counts": dict(s_counts)}
            )
    return {
        "words": n_words,
        "sentences": len(sents),
        "counts": dict(counts),
        "sents": sents,
    }


# ------------------------------------------------------------------ aggregation


def rates(sents: list[dict[str, Any]], weights: list[float]) -> dict[str, float]:
    total_words = sum(s["n"] for s in sents) or 1
    out = {
        m: 1000 * sum(s["counts"].get(m, 0) for s in sents) / total_words
        for m in MEASURES
        if m != "deplen"
    }
    bin_means: list[float | None] = []
    for b in range(len(BINS)):
        arcs = [a for s in sents if s["bin"] == b for a in s["arcs"]]
        bin_means.append(sum(arcs) / len(arcs) if arcs else None)
    used = [(w, m) for w, m in zip(weights, bin_means, strict=False) if m is not None]
    wsum = sum(w for w, _ in used) or 1
    out["deplen"] = sum(w * m for w, m in used) / wsum
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", nargs="+", required=True, help="run directories")
    ap.add_argument(
        "--baseline", required=True, help="baseline run directory (sets z and weights)"
    )
    ap.add_argument("--nltk", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--boot", type=int, default=1000)
    ap.add_argument(
        "--parser",
        default="en_core_web_trf",
        help="spaCy pipeline; the paper parsed with en_core_web_trf",
    )
    args = ap.parse_args()

    wn = load_wordnet(args.nltk)
    nlp = spacy.load(args.parser)
    caches: dict[str, Any] = {"den": {}, "noun": {}, "verb": {}}

    responses: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for d in args.runs:
        for f in sorted(Path(d).glob("*.json")):
            rec = json.loads(f.read_text(encoding="utf-8"))
            text = rec.get("result_text")
            if not text:
                print(f"skip {f.name}: no result", file=sys.stderr)
                continue
            scored = score_response(text, nlp, wn, caches)
            scored.update(
                tag=rec["tag"],
                output_tokens=rec.get("output_tokens"),
                cost_usd=rec.get("cost_usd"),
                served_ok=rec.get("served_as_requested"),
                baseline=Path(d).resolve() == Path(args.baseline).resolve(),
                gist=bool(
                    re.search(r"random|50/50|50-50|coin|chance|odds", text, re.I)
                    and re.search(
                        r"compar|phone|call|e-?mail|radio|classical|"
                        r"ordinary|speed of light|light-speed|slower than light",
                        text,
                        re.I,
                    )
                ),
            )
            responses[(rec["model"], rec["effort"])].append(scored)

    base_sents = [
        s for rs in responses.values() for r in rs if r["baseline"] for s in r["sents"]
    ]
    arc_share = [
        sum(len(s["arcs"]) for s in base_sents if s["bin"] == b)
        for b in range(len(BINS))
    ]
    weights = [a / (sum(arc_share) or 1) for a in arc_share]

    cells: dict[str, dict[str, Any]] = {}
    for (model, effort), rs in responses.items():
        sents = [s for r in rs for s in r["sents"]]
        cells[f"{model}|{effort}"] = {
            "model": model,
            "effort": effort,
            "n": len(rs),
            "baseline": all(r["baseline"] for r in rs),
            "rates": rates(sents, weights),
            "words_mean": statistics.mean(r["words"] for r in rs),
            "sent_len_mean": sum(r["words"] for r in rs)
            / max(1, sum(r["sentences"] for r in rs)),
            "long_sent_share": sum(1 for s in sents if s["n"] > 30)
            / max(1, len(sents)),
            "out_tokens_mean": statistics.mean((r["output_tokens"] or 0) for r in rs),
            "cost_usd": sum((r["cost_usd"] or 0) for r in rs),
            "gist_pass": sum(r["gist"] for r in rs),
            "served_ok": all(r["served_ok"] for r in rs),
        }

    base_cells = [c for c in cells.values() if c["baseline"]]
    mu = {m: statistics.mean(c["rates"][m] for c in base_cells) for m in MEASURES}
    sd = {
        m: statistics.pstdev([c["rates"][m] for c in base_cells]) or 1.0
        for m in MEASURES
    }

    def composite(r: dict[str, float]) -> float:
        return statistics.mean((r[m] - mu[m]) / sd[m] for m in MEASURES)

    rng = random.Random(20261125)
    for key, c in cells.items():
        model, effort = key.split("|")
        rs = responses[(model, effort)]
        c["z"] = {m: (c["rates"][m] - mu[m]) / sd[m] for m in MEASURES}
        c["composite"] = composite(c["rates"])
        draws: list[float] = []
        for _ in range(args.boot):
            pick = [rs[rng.randrange(len(rs))] for _ in rs]
            sents = [
                r["sents"][rng.randrange(len(r["sents"]))]
                for r in pick
                for _ in r["sents"]
            ]
            draws.append(composite(rates(sents, weights)))
        draws.sort()
        c["ci95"] = [draws[int(0.025 * len(draws))], draws[int(0.975 * len(draws)) - 1]]

    out = {
        "parser": f"{args.parser} {nlp.meta.get('version', 'unknown')}",
        "weights": weights,
        "mu": mu,
        "sd": sd,
        "measures": MEASURES,
        "cells": cells,
    }
    Path(args.out).write_text(json.dumps(out, indent=2), encoding="utf-8")

    rows = sorted(cells.values(), key=lambda c: (c["model"], c["effort"]))
    print(
        f"{'model':20} {'effort':7} {'comp':>6} {'ci95':>14} "
        + " ".join(f"{m[:8]:>8}" for m in MEASURES)
        + "   words  slen  otok gist"
    )
    for c in sorted(rows, key=lambda c: c["composite"]):
        print(
            f"{c['model']:20} {c['effort']:7} {c['composite']:6.2f} "
            f"[{c['ci95'][0]:5.2f},{c['ci95'][1]:5.2f}] "
            + " ".join(f"{c['rates'][m]:8.2f}" for m in MEASURES)
            + f"  {c['words_mean']:6.0f} {c['sent_len_mean']:5.1f} {c['out_tokens_mean']:5.0f} "
            f"{c['gist_pass']}/{c['n']}"
        )


if __name__ == "__main__":
    main()
