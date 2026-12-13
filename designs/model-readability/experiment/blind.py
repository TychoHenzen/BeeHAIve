"""Blind rewrite of the Sonnet 5.5 answer: claims out, then prose from claims alone.

Step 1: Sonnet 4.5 reads the source answer and lists the claims it makes.
Step 2: a fresh Sonnet 4.5 run, which never sees the source, writes an
explanation from the original question plus that claim list.

Both steps use the isolated runner from run_models.py, so the only thing that
differs from rephrase.py is whether the writer sees the source text.
"""

from __future__ import annotations

import argparse
import json
import random
from pathlib import Path

from run_models import PROMPT, run_one

MODEL = "claude-sonnet-4-5"

EXTRACT_PROMPT = (
    "List every claim the following explanation makes, so that another writer "
    "could cover the same ground without seeing it. One claim per line, each a "
    "short plain statement in your own words. Do not copy its phrasing, its "
    "examples or its order. Output only the list.\n\n---\n\n{source}"
)

# ASSUMPTION: the writer gets the original question so it knows the task and
# the reader; the source answer itself is the only thing withheld. Examples and
# analogies are the writer's choice, as they would be in a fresh answer.
WRITE_PROMPT = (
    "{question}\n\nYour explanation must make every one of the following points. "
    "Order them and choose your own examples as you see fit.\n\n{claims}"
)

# ASSUMPTION: the extractor saw the source, so its list order can carry the
# source's structure; a fixed-seed shuffle removes that channel.
SEED = 20261125


def text_of(path: Path) -> str:
    text = json.loads(path.read_text(encoding="utf-8")).get("result_text")
    if not text:
        raise SystemExit(f"no result in {path}")
    return str(text)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--source", required=True, help="run record holding the answer to rewrite"
    )
    ap.add_argument("--out", required=True)
    ap.add_argument("--work", required=True, help="root for per-run empty cwds")
    ap.add_argument("--timeout", type=int, default=420)
    args = ap.parse_args()
    out = Path(args.out)
    extract_dir, write_dir = out / "extract", out / "write"
    extract_dir.mkdir(parents=True, exist_ok=True)
    write_dir.mkdir(parents=True, exist_ok=True)
    work = Path(args.work)

    source = text_of(Path(args.source))
    print(
        json.dumps(
            run_one(
                MODEL,
                "none",
                1,
                extract_dir,
                work,
                EXTRACT_PROMPT.format(source=source),
                args.timeout,
            )
        )
    )
    raw = text_of(extract_dir / f"{MODEL}__none__s1.json")
    claims = [ln.strip().lstrip("-*0123456789.) ").strip() for ln in raw.splitlines()]
    claims = [c for c in claims if c]
    random.Random(SEED).shuffle(claims)
    claim_text = "\n".join(f"- {c}" for c in claims)
    (out / "claims.txt").write_text(claim_text + "\n", encoding="utf-8")

    print(
        json.dumps(
            run_one(
                MODEL,
                "none",
                1,
                write_dir,
                work,
                WRITE_PROMPT.format(question=PROMPT, claims=claim_text),
                args.timeout,
            )
        )
    )


if __name__ == "__main__":
    main()
