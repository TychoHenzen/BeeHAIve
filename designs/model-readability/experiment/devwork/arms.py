"""Compare ways to fix a gate-rejected development message.

For each picked case (data/picked.json, from build_cases.py) the arms are:

  draft     the message the readability gate rejected
  accepted  the message the turn ended with once the gate let it through
            (written by the same session, with its full context)
  wanted    the gate reader's own WANTED rewrite of the draft, two per case
  blind     the current blind-rewrite skill (seed_skill.md), three per case

Each text is judged on:
  pass      the live gate's verdict, replayed with its own code (reader.py)
  owner     share of the draft's owner-needed points the text keeps
  full      share of all the draft's points, process narration included
  words     length against the draft
  dev       readability composite refit on development messages (secondary)

Stages, each cached and safe to rerun:
    python arms.py gold | blind | read | judge | report
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import re
import statistics as st
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
EXP = HERE.parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(EXP / "skillopt"))
sys.path.insert(0, str(EXP))
import settings  # noqa: E402
from claims import CHANGED_CREDIT, JUDGE_EFFORT, JUDGE_MODEL, _dicts, judge, parse_json  # noqa: E402
from reader import picked, problem_count, read, read_all  # noqa: E402
from run_models import run_one  # noqa: E402
from skill_rollout import EFFORT, MODEL, passage_of, result_text, split_skill  # noqa: E402

RUNS = HERE / "runs"
SEED_SKILL = EXP / "skillopt" / "seed_skill.md"
BLIND_SAMPLES = (1, 2, 3)
READS = (1, 2)
MIN_OWNER = 0.9

# ASSUMPTION (Medium): for a development message, "the same information" is
# what the owner needs to know what happened, act or decide. The assistant's
# narration of its own process is what the gate tells it to cut, so it is
# tagged and reported, but only owner-needed points must survive.
GOLD_PROMPT = (
    "Below is the last message an AI assistant sent its owner at the end of a "
    "turn of software development work, with the owner's request and the last "
    "message the owner replied to. List every distinct point the new message "
    "tells the owner: results, findings, causes, decisions, recommendations, "
    "caveats, and anything the owner must do or decide. Write each point as one "
    "short plain sentence in your own words, with its strength as the message "
    "states it: always, usually, sometimes or never. Tag each point's need:\n"
    "- owner: the owner needs it to know what happened, to act, or to decide.\n"
    "- process: it only narrates the assistant's own process: searches, tools "
    "that failed, retries, notes it made for itself or for a hook, or counts and "
    "file names the owner did not ask for.\n\n"
    "Reply with JSON only, in this shape:\n"
    '{{"claims": [{{"claim": "...", "strength": "always", "need": "owner"}}]}}\n\n'
    "THE OWNER'S REQUEST:\n{request}\n\nTHE LAST MESSAGE THE OWNER REPLIED TO:\n"
    "{last_read}\n\nTHE NEW MESSAGE:\n---\n{draft}\n---"
)

# The harness stands in for the skill's orchestrator: it briefs the extractor
# on the target and the stated task, as EXTRACT_BRIEF does for a standalone
# answer. This first version made every owner-needed point REQUIRED, so the
# contract left the writer nothing to cut: 9 to 42 REQUIRED claims against 1
# to 7 OBSERVED, and rewrites as long as the draft. The blind arm on the
# picked cases was measured with it.
EXTRACT_BRIEF_KEEP_ALL = (
    "Target: the message below. It is the last message an AI assistant sent "
    "its owner at the end of a turn of development work. The owner reads only "
    "this message, often on a phone.\n\nWhat the owner typed:\n{request}\n\n"
    "The last message from the assistant that the owner replied to:\n"
    "{last_read}\n\nNo other document depends on this message, so the "
    "dependency census and the leak list are empty. The stated task is that the "
    "replacement keeps every point the owner needs to know what happened, to "
    'act, or to decide, so those claims are REQUIRED, with "stated task" as '
    "their proof. Narration of the assistant's own process (searches, failed "
    "tools, retries, notes it made for itself, counts and file names the owner "
    "did not ask for) is not needed by the owner: list it as OBSERVED. You "
    "cannot read files in this run; the message is inline. Reply with the "
    "contract report only.\n\n---\n\n{draft}"
)

# ASSUMPTION (Medium): the brief states the task and the reader, and leaves
# which claims the task requires to the extractor's own section, the part of
# the skill SkillOpt edits. The coverage floor in the reward stops it from
# dropping owner-needed points for free.
EXTRACT_BRIEF = (
    "Target: the message below. It is the last message an AI assistant sent "
    "its owner at the end of a turn of development work. The owner reads only "
    "this message, often on a phone, and wants to spend as little effort on it "
    "as they can.\n\nWhat the owner typed:\n{request}\n\n"
    "The last message from the assistant that the owner replied to:\n"
    "{last_read}\n\nNo other document depends on this message, so the "
    "dependency census and the leak list are empty. The stated task is a "
    "replacement the owner can read with little effort that still tells them "
    "what happened and lets them act or decide. You cannot read files in this "
    "run; the message is inline. Reply with the contract report only.\n\n"
    "---\n\n{draft}"
)

WRITE_BRIEF = (
    "Target: the last message an AI assistant sends its owner at the end of a "
    "turn of development work. The owner reads only this message, often on a "
    "phone.\n\nWhat the owner typed:\n{request}\n\nThe last message from the "
    "assistant that the owner replied to:\n{last_read}\n\nThe message that "
    "ended this turn has been deleted. Write its replacement from the claim "
    "contract below. You cannot write files in this run: put the finished "
    "message between a line holding only <passage> and a line holding only "
    "</passage>, then give your report.\n\n{contract}"
)

OBSERVED_SECTION = re.compile(r"^#+\s*OBSERVED\b.*?(?=^#+\s|\Z)", re.S | re.M)


def fill(template: str, **values: str) -> str:
    """str.format without reading braces inside the values as fields."""
    out = template
    for name, value in values.items():
        out = out.replace("{" + name + "}", value)
    return out


def context(case: dict[str, Any]) -> dict[str, str]:
    return {
        "request": case["request"] or "(none)",
        "last_read": case["last_read"] or "(none)",
        "draft": case["draft"],
    }


def gold(case: dict[str, Any]) -> list[dict[str, str]]:
    out = RUNS / "gold" / case["id"]
    out.mkdir(parents=True, exist_ok=True)
    run_one(
        JUDGE_MODEL,
        JUDGE_EFFORT,
        1,
        out,
        settings.WORK,
        fill(GOLD_PROMPT.replace("{{", "{").replace("}}", "}"), **context(case)),
        600,
    )
    data = parse_json(result_text(out / f"{JUDGE_MODEL}__{JUDGE_EFFORT}__s1.json"))
    claims = [
        {
            "claim": str(c["claim"]),
            "strength": str(c.get("strength", "")),
            "need": "process"
            if str(c.get("need", "")).lower() == "process"
            else "owner",
        }
        for c in _dicts((data or {}).get("claims"))
        if c.get("claim")
    ]
    if not claims:
        raise RuntimeError(f"no claim list for {case['id']}")
    return claims


def rewrite(
    skill: str,
    case: dict[str, Any],
    sample: int,
    base: Path,
    brief: str = EXTRACT_BRIEF,
) -> dict[str, str | None]:
    """One run of a skill version on a case: the contract, the writer's reply
    and the rewritten message (None when a stage returned nothing). Raises
    ValueError when the skill has lost a section marker.

    ASSUMPTION: the skill's human pruning of the OBSERVED list is simulated by
    dropping that list, since the brief told the extractor that OBSERVED holds
    the owner-irrelevant process."""
    extractor, writer = split_skill(skill)
    ex_dir, wr_dir = base / "extract", base / "write"
    ex_dir.mkdir(parents=True, exist_ok=True)
    wr_dir.mkdir(parents=True, exist_ok=True)
    run_one(
        MODEL,
        EFFORT,
        sample,
        ex_dir,
        settings.WORK,
        fill(brief, **context(case)),
        600,
        extractor,
    )
    contract = result_text(ex_dir / f"{MODEL}__{EFFORT}__s{sample}.json")
    if not contract:
        return {"contract": None, "reply": None, "passage": None}
    pruned = OBSERVED_SECTION.sub("", contract)
    run_one(
        MODEL,
        EFFORT,
        sample,
        wr_dir,
        settings.WORK,
        fill(
            WRITE_BRIEF,
            request=case["request"] or "(none)",
            last_read=case["last_read"] or "(none)",
            contract=pruned,
        ),
        600,
        writer,
    )
    reply = result_text(wr_dir / f"{MODEL}__{EFFORT}__s{sample}.json")
    return {
        "contract": contract,
        "reply": reply,
        "passage": passage_of(reply) if reply else None,
    }


def blind(case: dict[str, Any], sample: int) -> str | None:
    """One run of the current skill (seed_skill.md) on a test case, under the
    brief its results were measured with."""
    skill = SEED_SKILL.read_text(encoding="utf-8")
    return rewrite(
        skill, case, sample, RUNS / "blind" / case["id"], EXTRACT_BRIEF_KEEP_ALL
    )["passage"]


def texts(case: dict[str, Any]) -> dict[str, str]:
    """Every arm's text for a case, as far as the earlier stages produced it."""
    out = {"draft": case["draft"], "accepted": case["accepted"]}
    for k in READS:
        path = RUNS / "reader" / case["id"] / f"draft__r{k}.json"
        if path.exists():
            wanted = json.loads(path.read_text(encoding="utf-8")).get("wanted")
            if wanted:
                out[f"wanted{k}"] = str(wanted)
    for s in BLIND_SAMPLES:
        path = RUNS / "blind" / case["id"] / "write" / f"{MODEL}__{EFFORT}__s{s}.json"
        if path.exists():
            reply = result_text(path)
            passage = passage_of(reply) if reply else None
            if passage:
                out[f"blind{s}"] = passage
    return out


def coverage(claims: list[dict[str, str]], text: str, out_dir: Path) -> dict[str, Any]:
    """Share of all points (full) and of owner-needed points (owner) the text
    keeps, plus each owner point it lost or changed. Judged once per out_dir."""
    res = judge(claims, text, out_dir, settings.WORK)
    if not res["ok"]:  # no usable verdicts: count nothing as kept
        return {
            "ok": False,
            "full": 0.0,
            "owner": 0.0,
            "lost": ["the judge returned no verdicts"],
        }
    kinds: list[str] = res["verdicts"]
    lost_notes = iter(res["lost"])  # one note per point not kept, in point order
    credit = {"kept": 1.0, "changed": CHANGED_CREDIT}
    owner: list[float] = []
    lost: list[str] = []
    for kind, claim in zip(kinds, claims, strict=False):
        note = next(lost_notes) if kind != "kept" else ""
        if claim["need"] == "owner":
            owner.append(credit.get(kind, 0.0))
            if note:
                lost.append(note)
    return {
        "ok": True,
        "full": res["coverage"],
        "owner": sum(owner) / len(owner) if owner else 1.0,
        "lost": lost,
    }


def stage_gold() -> None:
    with cf.ThreadPoolExecutor(12) as pool:
        lists = list(pool.map(gold, picked()))
    for case, claims in zip(picked(), lists, strict=False):
        print(
            case["id"],
            len(claims),
            "points,",
            sum(c["need"] == "owner" for c in claims),
            "owner-needed",
        )


def stage_blind() -> None:
    jobs = [(c, s) for c in picked() for s in BLIND_SAMPLES]
    with cf.ThreadPoolExecutor(12) as pool:
        got = list(pool.map(lambda j: blind(*j), jobs))
    print(f"blind rewrites: {sum(g is not None for g in got)}/{len(jobs)}")


def stage_read() -> None:
    jobs: list[tuple[dict[str, Any], str, str, int]] = []
    for c in picked():
        for arm, text in texts(c).items():
            if arm.startswith("blind"):
                jobs += [(c, arm, text, k) for k in READS]
            elif arm.startswith("wanted"):
                jobs.append((c, arm, text, 1))
    res = read_all(jobs, workers=8)
    print(f"reads {len(res)}, errors {sum('error' in r for r in res)}")


def stage_judge() -> None:
    jobs = [
        (c, arm, text)
        for c in picked()
        for arm, text in texts(c).items()
        if arm != "draft"
    ]
    claims = {c["id"]: gold(c) for c in picked()}
    with cf.ThreadPoolExecutor(12) as pool:
        res = list(
            pool.map(
                lambda j: coverage(
                    claims[j[0]["id"]], j[2], RUNS / "judge" / j[0]["id"] / j[1]
                ),
                jobs,
            )
        )
    print(f"judged {len(res)}, failed {sum(not r['ok'] for r in res)}")


def stage_report() -> None:
    sys.path.insert(0, str(HERE))
    from paired_check import dev_composite  # noqa: PLC0415
    from readability_client import ReadabilityClient  # noqa: PLC0415

    stats = json.loads((HERE / "data" / "dev_stats.json").read_text(encoding="utf-8"))
    scorer = ReadabilityClient(
        settings.SCORER_PYTHON,
        settings.SCORER_PYTHONPATH,
        settings.STATS,
        settings.NLTK_DIR,
    )
    rows: list[dict[str, Any]] = []
    for c in picked():
        claims = gold(c)
        for arm, text in texts(c).items():
            group = re.sub(r"\d+$", "", arm)
            reads = [
                read(c, arm, text, k)
                for k in READS
                if (RUNS / "reader" / c["id"] / f"{arm}__r{k}.json").exists()
            ]
            cov = (
                coverage(claims, text, RUNS / "judge" / c["id"] / arm)
                if arm != "draft"
                else {"owner": 1.0, "full": 1.0}
            )
            dev = dev_composite(
                scorer.score(re.sub(r"^```.*?^```", "\n", text, flags=re.S | re.M))[
                    "z"
                ],
                stats,
            )
            rows.append(
                {
                    "case": c["id"],
                    "arm": arm,
                    "group": group,
                    "pass": [r["passed"] for r in reads if "passed" in r],
                    "problems": [
                        problem_count(r["problems"]) for r in reads if "problems" in r
                    ],
                    "owner": cov["owner"],
                    "full": cov["full"],
                    "ratio": len(text.split()) / max(1, len(c["draft"].split())),
                    "dev": dev,
                }
            )
    scorer.close()
    (HERE / "runs" / "report.json").write_text(
        json.dumps(rows, indent=1), encoding="utf-8"
    )
    print(
        f"{'arm':9s} {'texts':>5s} {'gate pass':>10s} {'problems':>8s} {'owner kept':>10s} "
        f"{'owner>=.9':>9s} {'all kept':>8s} {'length':>6s} {'dev score':>9s} {'pass+owner':>10s}"
    )
    for group in ("draft", "accepted", "wanted", "blind"):
        rs = [r for r in rows if r["group"] == group]
        reads = [p for r in rs for p in r["pass"]]
        both = [p and r["owner"] >= MIN_OWNER for r in rs for p in r["pass"]]
        probs = [p for r in rs for p in r["problems"]]
        print(
            f"{group:9s} {len(rs):5d} {sum(reads):4d}/{len(reads):<5d} "
            f"{st.mean(probs) if probs else float('nan'):8.1f} {st.mean(r['owner'] for r in rs):10.2f} "
            f"{sum(r['owner'] >= MIN_OWNER for r in rs):4d}/{len(rs):<4d} {st.mean(r['full'] for r in rs):8.2f} "
            f"{st.mean(r['ratio'] for r in rs):6.2f} {st.mean(r['dev'] for r in rs):+9.2f} "
            f"{sum(both):5d}/{len(both):<4d}"
        )


if __name__ == "__main__":
    {
        "gold": stage_gold,
        "blind": stage_blind,
        "read": stage_read,
        "judge": stage_judge,
        "report": stage_report,
    }[sys.argv[1]]()
