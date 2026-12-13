"""Build the SkillOpt data for the blind-rewrite optimization.

Stages, each resumable (run_one skips a call whose output already exists):
  sources  Sonnet 5.5 answers each question once; these are the passages the
           skill rewrites. Sonnet 5.5 reads hardest of the 15 models, so its
           answers leave the most room to simplify.
  gold     a fixed judge model lists the claims in each source.
  refs     Sonnet 4.5 answers each test question three times. On the
           entanglement question Sonnet 4.5 averages -1.04, so its score on
           another question shows where -1 sits for that topic.
  items    writes data/{train,val,test}/items.json for SkillOpt.

q00 is the entanglement question; its source is the Sonnet 5.5 answer the
earlier rephrase and blind runs used, so the final test includes it.
"""

from __future__ import annotations

import argparse
import concurrent.futures as cf
import json
import random
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
from functools import partial  # noqa: E402

from claims import gold_claims, parse_json  # noqa: E402
from run_models import PROMPT, run_one  # noqa: E402

RUNS = HERE / "data_runs"
DATA = HERE / "data"
ENTANGLEMENT_SOURCE = (
    HERE.parent / "runs" / "rephrase" / "claude-sonnet-5-5__medium__s1.json"
)
ENTANGLEMENT_REFS = sorted(
    (HERE.parent / "runs" / "baseline").glob("claude-sonnet-4-5__none__s*.json")
)

SOURCE_MODEL, SOURCE_EFFORT = "claude-sonnet-5-5", "medium"
REF_MODEL, REF_EFFORT, REF_SAMPLES = "claude-sonnet-4-5", "none", 3
SPLIT_SEED = 20261125
N_TRAIN, N_VAL = 12, 6
# ASSUMPTION: two rewrites per val and test question halve the noise of a
# single stochastic rewrite; train questions run once per step.
EVAL_SAMPLES = 2


def questions() -> list[dict[str, str]]:
    qs: list[dict[str, str]] = json.loads(
        (HERE / "questions.json").read_text(encoding="utf-8")
    )
    out = [{"id": "q00", "field": "physics", "question": PROMPT}]
    for q in qs:
        out.append(
            {
                "id": q["id"],
                "field": q["field"],
                "question": (
                    f"Explain {q['concept']}. Write for a curious adult with no "
                    f"{q['field']} background. Answer in plain prose paragraphs."
                ),
            }
        )
    return out


def split() -> dict[str, list[str]]:
    ids = [q["id"] for q in questions() if q["id"] != "q00"]
    random.Random(SPLIT_SEED).shuffle(ids)
    return {
        "train": ids[:N_TRAIN],
        "val": ids[N_TRAIN : N_TRAIN + N_VAL],
        "test": ["q00"] + ids[N_TRAIN + N_VAL :],
    }


def text_of(path: Path) -> str:
    text = json.loads(path.read_text(encoding="utf-8")).get("result_text")
    if not text:
        raise RuntimeError(f"no result in {path}")
    return str(text)


def source_path(qid: str) -> Path:
    if qid == "q00":
        return ENTANGLEMENT_SOURCE
    return RUNS / "source" / qid / f"{SOURCE_MODEL}__{SOURCE_EFFORT}__s1.json"


def parallel(jobs: list[Any], workers: int) -> None:
    with cf.ThreadPoolExecutor(workers) as pool:
        for fut in cf.as_completed([pool.submit(j) for j in jobs]):
            print(json.dumps(fut.result()), flush=True)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("stage", choices=["sources", "gold", "refs", "items"])
    ap.add_argument("--work", required=True, help="root for per-run empty cwds")
    ap.add_argument("--workers", type=int, default=6)
    args = ap.parse_args()
    work = Path(args.work)
    qs = {q["id"]: q for q in questions()}
    parts = split()

    if args.stage == "sources":
        parallel(
            [
                partial(
                    run_one,
                    SOURCE_MODEL,
                    SOURCE_EFFORT,
                    1,
                    RUNS / "source" / qid,
                    work,
                    q["question"],
                    600,
                )
                for qid, q in qs.items()
                if qid != "q00"
            ],
            args.workers,
        )
    elif args.stage == "gold":

        def gold(qid: str) -> dict[str, Any]:
            claims = gold_claims(
                qs[qid]["question"],
                text_of(source_path(qid)),
                RUNS / "gold" / qid,
                work,
            )
            return {"id": qid, "claims": len(claims)}

        parallel([partial(gold, qid) for qid in qs], args.workers)
    elif args.stage == "refs":
        parallel(
            [
                partial(
                    run_one,
                    REF_MODEL,
                    REF_EFFORT,
                    s,
                    RUNS / "ref" / qid,
                    work,
                    qs[qid]["question"],
                    600,
                )
                for qid in parts["test"]
                if qid != "q00"
                for s in range(1, REF_SAMPLES + 1)
            ],
            args.workers,
        )
    else:
        for name, ids in parts.items():
            items: list[dict[str, Any]] = []
            for qid in ids:
                source = text_of(source_path(qid))
                gold_file = RUNS / "gold" / qid / "claude-opus-5-5__medium__s1.json"
                claims = (parse_json(text_of(gold_file)) or {})["claims"]
                samples = [1] if name == "train" else list(range(1, EVAL_SAMPLES + 1))
                for s in samples:
                    items.append(
                        {
                            "id": qid if name == "train" else f"{qid}~s{s}",
                            "qid": qid,
                            "sample": s,
                            "task_type": qs[qid]["field"],
                            "question": qs[qid]["question"],
                            "source": source,
                            "source_words": len(source.split()),
                            "claims": claims,
                        }
                    )
            out = DATA / name
            out.mkdir(parents=True, exist_ok=True)
            (out / "items.json").write_text(
                json.dumps(items, indent=1), encoding="utf-8"
            )
            print(name, len(items), "items", ids)
        refs = {
            qid: [
                str(p)
                for p in (
                    ENTANGLEMENT_REFS
                    if qid == "q00"
                    else sorted((RUNS / "ref" / qid).glob("*.json"))
                )
            ]
            for qid in parts["test"]
        }
        (DATA / "test_refs.json").write_text(
            json.dumps(refs, indent=1), encoding="utf-8"
        )


if __name__ == "__main__":
    main()
