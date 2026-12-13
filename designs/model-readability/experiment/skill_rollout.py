"""Run the blind-rewrite prose agents on one source passage, outside Claude Code.

The "skill" is one Markdown document with two sections, the contract
extractor's instructions and the blind writer's instructions, split at the
marker lines below. This is the document SkillOpt edits. Each section becomes
the system prompt of one isolated `claude -p` call (run_models.run_one), the
way a Claude Code subagent gets its agent body as its system prompt.

Step 1: the extractor reads the source and returns a claim contract.
Step 2: a fresh writer reads only the question and that contract, and returns
the replacement passage between <passage> tags.

Build the seed document from the dod-guard source agents with --seed.
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path

from run_models import run_one

EXTRACTOR_MARK = "<!-- SECTION: EXTRACTOR -->"
WRITER_MARK = "<!-- SECTION: WRITER -->"

# ASSUMPTION: the agents run on the `sonnet` alias with no effort flag, as
# their frontmatter says (model: sonnet, no effort); served_models records
# which model that alias reached.
MODEL = "sonnet"
EFFORT = "none"

AGENTS = Path.home() / "mcp-servers" / "dod-guard" / "plugins" / "dod-guard" / "agents"

# ASSUMPTION: a standalone answer has no dependents, so the census and leak
# list are empty, and the stated task ("keep every point") is what makes each
# claim REQUIRED. Without that line every claim is OBSERVED and the writer,
# told to carry REQUIRED claims, may drop them. The real skill has a human
# prune OBSERVED claims; this harness passes the whole contract unpruned.
EXTRACT_BRIEF = (
    "Target: the passage below. It is a standalone answer to this question, "
    "written for the reader the question names:\n\n{question}\n\n"
    "No other document depends on it, so the dependency census and the leak "
    "list are empty. The stated task is that the replacement keeps every "
    'point this passage makes, so every claim is REQUIRED, with "stated '
    'task" as its proof. You cannot read files in this run; the passage is '
    "inline. Reply with the contract report only.\n\n---\n\n{source}"
)

# ASSUMPTION: the writer sees the question, because the question is the
# context the passage sits in, the way a section heading and its neighbours
# are for a passage inside a document. It never sees the source.
WRITE_BRIEF = (
    "Target: a standalone answer to this question, for the reader it "
    "names:\n\n{question}\n\nThe passage that answered it has been deleted. "
    "Write its replacement from the claim contract below. You cannot write "
    "files in this run: put the finished passage between a line holding only "
    "<passage> and a line holding only </passage>, then give your report."
    "\n\n{contract}"
)


def split_skill(text: str) -> tuple[str, str]:
    """Return (extractor, writer) sections; raise if a marker is missing."""
    if text.count(EXTRACTOR_MARK) != 1 or text.count(WRITER_MARK) != 1:
        raise ValueError("skill must hold each section marker exactly once")
    head, rest = text.split(EXTRACTOR_MARK, 1)
    extractor, writer = rest.split(WRITER_MARK, 1)
    if WRITER_MARK in head:
        raise ValueError("writer section must follow the extractor section")
    return extractor.strip(), writer.strip()


def passage_of(reply: str) -> str | None:
    m = re.search(r"^<passage>\s*$(.*?)^</passage>\s*$", reply, re.S | re.M)
    return m.group(1).strip() if m else None


def result_text(path: Path) -> str | None:
    text = json.loads(path.read_text(encoding="utf-8")).get("result_text")
    return str(text) if text else None


def rollout(
    skill: str,
    question: str,
    source: str,
    out_dir: Path,
    work: Path,
    sample: int = 1,
    timeout_s: int = 600,
    writer_model: str = MODEL,
) -> dict[str, object]:
    """Run extract then write; return the passage, contract and call records.

    writer_model swaps only the blind writer's model, to test whether the
    writer model rather than the skill text limits readability.
    """
    extractor, writer = split_skill(skill)
    ex_dir, wr_dir = out_dir / "extract", out_dir / "write"
    ex_dir.mkdir(parents=True, exist_ok=True)
    wr_dir.mkdir(parents=True, exist_ok=True)

    run_one(
        MODEL,
        EFFORT,
        sample,
        ex_dir,
        work,
        EXTRACT_BRIEF.format(question=question, source=source),
        timeout_s,
        extractor,
    )
    contract = result_text(ex_dir / f"{MODEL}__{EFFORT}__s{sample}.json")
    if not contract:
        return {"ok": False, "stage": "extract"}
    run_one(
        writer_model,
        EFFORT,
        sample,
        wr_dir,
        work,
        WRITE_BRIEF.format(question=question, contract=contract),
        timeout_s,
        writer,
    )
    reply = result_text(wr_dir / f"{writer_model}__{EFFORT}__s{sample}.json")
    passage = passage_of(reply) if reply else None
    return {
        "ok": passage is not None,
        "stage": "write" if passage is None else "done",
        "contract": contract,
        "reply": reply,
        "passage": passage,
    }


def seed() -> str:
    def body(name: str) -> str:
        text = (AGENTS / f"{name}.md").read_text(encoding="utf-8")
        return text.split("---", 2)[2].strip()  # drop YAML frontmatter

    return (
        f"{EXTRACTOR_MARK}\n\n{body('blind-prose-contract-extractor')}\n\n"
        f"{WRITER_MARK}\n\n{body('blind-prose-writer')}\n"
    )


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument(
        "--seed", help="write the seed skill document to this path and stop"
    )
    ap.add_argument("--skill", help="skill document to run")
    ap.add_argument("--question")
    ap.add_argument("--source", help="run record holding the passage to rewrite")
    ap.add_argument("--out")
    ap.add_argument("--work")
    args = ap.parse_args()
    if args.seed:
        Path(args.seed).write_text(seed(), encoding="utf-8")
        return
    source = result_text(Path(args.source))
    if not source:
        raise SystemExit(f"no result in {args.source}")
    out = Path(args.out)
    res = rollout(
        Path(args.skill).read_text(encoding="utf-8"),
        args.question,
        source,
        out,
        Path(args.work),
    )
    if res.get("passage"):
        # A record score.py and anchoring.py can read like any other run.
        (out / "passage.json").write_text(
            json.dumps(
                {
                    "tag": "skill-rewrite__none__s1",
                    "model": "skill-rewrite",
                    "effort": "none",
                    "sample": 1,
                    "result_text": res["passage"],
                },
                indent=2,
            ),
            encoding="utf-8",
        )
    print(json.dumps({k: res[k] for k in ("ok", "stage")}))


if __name__ == "__main__":
    main()
