"""SkillOpt environment: optimize the blind-rewrite skill on real development messages.

Each item is an end-of-turn message the owner's readability gate rejected
(make_split.py). One rollout rewrites it with the current skill document
(arms.rewrite: extractor, OBSERVED dropped, blind writer), then scores it:

  pass    the share of READS replays of the live gate (reader.py) that let
          the rewrite through
  owner   the share of the draft's owner-needed points the rewrite keeps,
          judged by the fixed Opus judge against arms.gold's point list
  short   how little the gate reader cut in its own version of the rewrite:
          1 at a cut of CUT_OK or less (below the gate's "too long" bar),
          0 at CUT_ZERO or more, mean over the reads

soft = max(0, 0.7 * pass + 0.3 * short - OWNER_PENALTY * shortfall), where
shortfall = max(0, OWNER_FLOOR - owner). The study's bar is gate pass at least
79 percent with owner points above 76 percent, so the gate verdict is the
goal and 0.76 a floor: keeping more than the floor earns nothing.

"Too long" is the gate's commonest rejection, so the short term gives the val
gate a graded signal before rewrites pass outright. (The reader lists problems
even on reads that pass, so a problem count barely varies.)

The shape was chosen on cached results (rescore.py). A first run multiplied
by an owner ramp that reached full credit at 0.8; its step 1 retreated to
keeping everything (gate pass 23 percent, owner 0.95) and still scored higher
than the seed. Under this shape the accepted finals score highest of all
arms, and that retreat no longer pays. A penalty of 3 or more makes it pay
again; 1 lets a rewrite that drops a fifth of the owner points beat the
accepted finals.

hard = every read passes and owner >= OWNER_FLOOR.
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import re
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "skillopt"))

from arms import coverage, gold, rewrite  # noqa: E402
from blindrewrite_env import BlindRewriteAdapter  # noqa: E402
from reader import problem_count, read  # noqa: E402

READS = 3
OWNER_FLOOR = 0.76
OWNER_PENALTY = 2.0
CUT_OK, CUT_ZERO = 0.3, 0.6
WANTED_WORDS = 400


def wanted_cut(size: str) -> float:
    """Share of the message the reader's own version cut, from the gate's
    'N -> M words' size note."""
    before, after = (int(n) for n in re.findall(r"\d+", size)[:2])
    return 1 - after / before if before else 0.0


def clip(text: str, words: int) -> str:
    parts = text.split()
    return text if len(parts) <= words else " ".join(parts[:words]) + " [cut]"


class DevRewriteAdapter(BlindRewriteAdapter):
    def rollout(
        self,
        env_manager: list[dict[str, Any]],
        skill_content: str,
        out_dir: str,
        **kwargs: Any,
    ) -> list[dict[str, Any]]:
        return self.run_all(env_manager, skill_content, out_dir)

    def _one(self, item: dict[str, Any], skill: str, task_dir: Path) -> dict[str, Any]:
        base = {
            "id": str(item["id"]),
            "task_type": item.get("task_type", ""),
            "task_description": item["question"],
            "n_turns": 2,
        }
        try:
            res = rewrite(skill, item, 1, task_dir / "calls")
        except ValueError as exc:  # the skill lost a section marker
            return {
                **base,
                "hard": 0,
                "soft": 0.0,
                "fail_reason": f"skill unusable: {exc}",
            }
        conversation: list[dict[str, Any]] = [
            {
                "role": "orchestrator",
                "content": (
                    "What the owner typed:\n"
                    + item["request"]
                    + "\n\nThe last message the owner replied to (shown to both agents):\n"
                    + clip(item["last_read"] or "(none)", 300)
                    + "\n\nThe rejected message, shown to the extractor only:\n"
                    + item["draft"]
                ),
            },
            {
                "role": "extractor",
                "content": res["contract"] or "(no contract returned)",
            },
            {"role": "writer", "content": res["reply"] or "(no reply)"},
        ]
        passage = res["passage"]
        if passage is None:
            reason = (
                "the extractor returned nothing"
                if res["contract"] is None
                else "the writer did not return its message between <passage> lines"
            )
            conversation.append({"role": "system", "content": f"FAILED: {reason}"})
            (task_dir / "conversation.json").write_text(
                json.dumps(conversation, indent=1), encoding="utf-8"
            )
            return {**base, "hard": 0, "soft": 0.0, "fail_reason": reason}

        with cf.ThreadPoolExecutor(READS + 1) as pool:
            reads_f = [
                pool.submit(read, item, "rewrite", passage, k, task_dir / "reads")
                for k in range(1, READS + 1)
            ]
            cov_f = pool.submit(coverage, gold(item), passage, task_dir / "judge")
            reads = [f.result() for f in reads_f]
            cov = cov_f.result()
        good = [r for r in reads if "error" not in r]
        passed = sum(bool(r["passed"]) for r in good)
        pass_rate = passed / len(good) if good else 0.0
        cut = sum(wanted_cut(r["size"]) for r in good) / len(good) if good else 1.0
        short = min(1.0, max(0.0, (CUT_ZERO - cut) / (CUT_ZERO - CUT_OK)))
        owner = float(cov["owner"])
        shortfall = max(0.0, OWNER_FLOOR - owner)
        soft = max(0.0, 0.7 * pass_rate + 0.3 * short - OWNER_PENALTY * shortfall)
        hard = int(bool(good) and passed == len(good) and owner >= OWNER_FLOOR)

        words, draft_words = len(passage.split()), len(item["draft"].split())
        floor_note = (
            "at or above the floor, so nothing to fix here"
            if not shortfall
            else "BELOW the floor: the lost points are listed at the end"
        )
        notes = [
            f"Goal: the owner's readability gate lets the rewrite through. It read the "
            f"rewrite {len(good)} times and let it through {passed} times.",
            f"Owner-needed points kept: {owner:.2f}. The floor is {OWNER_FLOOR:.2f}; "
            f"keeping more than the floor earns nothing. This rewrite is {floor_note}.",
            f"Length: {words} words; the rejected message had {draft_words}. "
            f"The gate reader's own versions cut {cut:.0%} of it on average; "
            f"the gate calls a message too long when that cut is {CUT_OK:.0%} or more.",
        ]
        for r in reads:
            if "error" in r:
                notes.append(f"Read {r['k']}: no verdict ({r['error'][:120]}).")
                continue
            verdict = "passed" if r["passed"] else f"rejected ({r['reason']})"
            notes.append(
                f"Read {r['k']}: {verdict}; the reader's own version: {r['size']}."
            )
            if problem_count(r["problems"]):
                notes.append(
                    f"Read {r['k']} problems the reader listed:\n{r['problems'].strip()}"
                )
        wanted = next(
            (str(r["wanted"]) for r in good if not r["passed"] and r.get("wanted")), ""
        )
        if wanted:
            notes.append(
                "What the gate reader wanted to read instead (from one rejecting read):\n"
                + clip(wanted, WANTED_WORDS)
            )
        if shortfall:
            notes += [f"Lost owner point - {x}" for x in cov["lost"][:8]]
        conversation.append({"role": "system", "content": "\n\n".join(notes)})
        (task_dir / "conversation.json").write_text(
            json.dumps(conversation, indent=1), encoding="utf-8"
        )

        reasons: list[str] = []
        if passed < len(good) or not good:
            reasons.append(f"gate rejected {len(good) - passed} of {len(good)} reads")
        if shortfall:
            reasons.append(f"lost owner points (kept {owner:.2f})")
        return {
            **base,
            "hard": hard,
            "soft": soft,
            "fail_reason": "; ".join(reasons),
            "pass_rate": pass_rate,
            "owner": owner,
            "wanted_cut": cut,
            "words": words,
            "draft_words": draft_words,
        }
