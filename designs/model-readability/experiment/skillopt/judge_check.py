"""Check the coverage judge before trusting it as the information gate.

On the entanglement source (q00) the judge should give the source itself
close to full coverage, and a copy with two paragraphs cut should lose about
the claims those paragraphs carried. The earlier rewrites are scored too, to
place the gate's threshold.
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import re
import sys
from pathlib import Path
from typing import Any

from claims import judge, parse_json

HERE = Path(__file__).resolve().parent
RUNS = HERE.parent / "runs"


def text_of(path: Path) -> str:
    return str(json.loads(path.read_text(encoding="utf-8"))["result_text"])


def main() -> None:
    work = Path(sys.argv[1])
    claims = (
        parse_json(
            text_of(
                HERE / "data_runs" / "gold" / "q00" / "claude-opus-5-5__medium__s1.json"
            )
        )
        or {}
    )["claims"]
    source = text_of(RUNS / "rephrase" / "claude-sonnet-5-5__medium__s1.json")
    paras = [p for p in re.split(r"\n\s*\n", source) if p.strip()]
    cut = "\n\n".join(p for i, p in enumerate(paras) if i not in (1, 3))
    texts = {
        "source": source,
        "source minus paragraphs 2 and 4": cut,
        "skill seed rewrite": text_of(RUNS / "skill-baseline" / "passage.json"),
        "plain rephrase (Sonnet 4.5)": text_of(
            RUNS / "rephrase" / "claude-sonnet-4-5__none__s1.json"
        ),
        "simplified blind (Sonnet 4.5)": text_of(
            RUNS / "blind" / "write" / "claude-sonnet-4-5__none__s1.json"
        ),
    }
    out = HERE / "data_runs" / "judge_check"

    def one(name: str) -> tuple[str, dict[str, Any]]:
        slug = re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-")
        return name, judge(claims, texts[name], out / slug, work)

    with cf.ThreadPoolExecutor(5) as pool:
        results = dict(pool.map(one, texts))
    share_cut = sum(len(paras[i].split()) for i in (1, 3)) / len(source.split())
    print(
        f"{len(claims)} claims; paragraphs 2 and 4 hold {share_cut:.0%} of the source's words"
    )
    for name in texts:
        r = results[name]
        print(f"{name:34} coverage {r['coverage']:.2f}  lost {len(r['lost'])}")


if __name__ == "__main__":
    main()
