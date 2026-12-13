"""Two-step experiment: Sonnet 5.5 answers the question, Sonnet 4.5 rephrases it.

Both calls use the same isolated `claude -p` setup as the main sitting
(run_models.run_one), so neither model sees settings, tools, memory or the
other's context beyond the answer text handed to the rephraser.
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from run_models import PROMPT, run_one

# ASSUMPTION: "rephrase" means a rewrite for the same reader that keeps every
# point, not a summary; the audience line from the original prompt is repeated
# so the rephraser targets the same reader.
REPHRASE_PROMPT = (
    "Rephrase the following explanation for the same reader: a curious adult "
    "with no physics background. Keep every point it makes. Answer in plain "
    "prose paragraphs.\n\n---\n\n{answer}"
)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--out", required=True)
    ap.add_argument("--work", required=True, help="root for per-run empty cwds")
    ap.add_argument("--timeout", type=int, default=420)
    args = ap.parse_args()
    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    work = Path(args.work)

    first = run_one(
        "claude-sonnet-5-5", "medium", 1, out_dir, work, PROMPT, args.timeout
    )
    print(json.dumps(first))
    answer_file = out_dir / "claude-sonnet-5-5__medium__s1.json"
    answer = json.loads(answer_file.read_text(encoding="utf-8")).get("result_text")
    if not answer:
        raise SystemExit("Sonnet 5.5 returned no answer; see " + str(answer_file))

    second = run_one(
        "claude-sonnet-4-5",
        "none",
        1,
        out_dir,
        work,
        REPHRASE_PROMPT.format(answer=answer),
        args.timeout,
    )
    print(json.dumps(second))


if __name__ == "__main__":
    main()
