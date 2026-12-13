"""Test the answer-only gate as it ships: the prompts on the dod-guard branch,
loaded through reader.py with no override. Reads are cached under
runs/holdout/<case>/.

    python test_holdout.py reads      # every gate read (about 80, sonnet)
    python test_holdout.py rewrites   # simulated rewrites (12, opus) and their reads
    python test_holdout.py report     # print the bars and write runs/holdout/summary.json

Pass bars, fixed before the run:
  six     The six rated drafts again. The finals the owner rejected are still
          blocked in at least 5 of 6, and d0030's WANTED drops the Dependabot
          decision in both reads.
  drafts  The six other held-out rejected drafts. WANTED read back as the
          message passes, except where the draft fails on content.
  ordinary  Finals of turns the old gate let through on the first try. Under
          80 words, at most 1 in 10 is blocked. Longer ones have no fixed bar:
          each block is checked by hand. Turns that asked to see something
          must pass when the message gives it.
  rewrite A model given the draft, the request and the filled-in feedback
          writes the rewrite. It lands within 1.2 x WANTED's length, and the
          gate passes it.
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import random
import re
import subprocess
import sys
import tempfile
from dataclasses import replace
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import gate_reader  # noqa: E402
import gate_transcript as gt  # noqa: E402
import gate_verdict  # noqa: E402
import reader  # noqa: E402  (puts the gate's hooks folder on sys.path)

OUT = HERE / "runs" / "holdout"
RATED = ("d0002", "d0030", "d0077", "d0078", "d0059", "d0056")
SEED = 20261126
PROJECTS = Path.home() / ".claude" / "projects"
SKIP_PROJECT = re.compile(r"Temp|scratchpad|G--Lily", re.I)
SKIP_SESSION = {"6c80f832-6a36-4ddc-ac51-0e1bb51397c2"}  # this study's own session
MODELS = {"claude-opus-5-5", "claude-sonnet-5-5"}
GATE_FEEDBACK = "would have to work too hard to read"
FENCE = re.compile(r"^```.*?^```", re.S | re.M)
# ASSUMPTION: a request that opens with one of these, or ends in a question
# mark, asks a question or asks to see something, so a full answer may be long.
SHOW = re.compile(
    r"^\W*(show|list|what|why|how|where|which|explain|tell me|give me|write out)\b|\?\s*$",
    re.I,
)
BANDS = ((0, 80), (80, 150), (150, 300), (300, 10**6))
PER_BAND, EVENTS, SHOWS = 6, 6, 5
REWRITE_ARGS = [
    "claude",
    "-p",
    "--model",
    "opus",
    "--tools",
    "",
    "--setting-sources",
    "",
    "--strict-mcp-config",
    "--no-session-persistence",
    "--disable-slash-commands",
]


def words(text: str) -> int:
    return len(FENCE.sub(" ", text).split())


def feedback_of(entry: dict[str, Any]) -> str:
    if entry.get("type") != "user" or entry.get("isSidechain"):
        return ""
    return gt.joined_text(gt.content_of(entry))


def scan_ordinary(path: Path) -> tuple[list[dict[str, Any]], bool]:
    """Finals of turns with no gate block, and whether the gate ran in this
    session."""
    turns: list[dict[str, Any]] = []
    seen, last_text, model, blocked, gated = gt.Seen(), "", "", False, False
    for entry in gt.read_entries(str(path)):
        text = gt.assistant_text(entry)
        if text:
            last_text, model = (
                text,
                str((entry.get("message") or {}).get("model") or ""),
            )
            continue
        if GATE_FEEDBACK in feedback_of(entry):
            blocked = gated = True
            continue
        if gt.starts_turn(entry):
            snap = replace(seen)
            if last_text and not blocked and model in MODELS and len(last_text) >= 80:
                turns.append(
                    {
                        "session": path.stem,
                        "project": path.parent.name,
                        "request": snap.request,
                        "last_read": snap.last_read,
                        "by_event": snap.by_event,
                        "text": last_text,
                    }
                )
            seen.start_turn(entry, last_text)
            last_text, blocked = "", False
    return turns, gated


def ordinary() -> list[dict[str, Any]]:
    path = OUT / "ordinary.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    gated: list[dict[str, Any]] = []
    every: list[dict[str, Any]] = []
    for p in sorted(PROJECTS.glob("*/*.jsonl")):
        if not SKIP_PROJECT.search(p.parent.name) and p.stem not in SKIP_SESSION:
            turns, ran = scan_ordinary(p)
            every += turns
            gated += turns if ran else []
    rng = random.Random(SEED)
    rng.shuffle(gated)
    rng.shuffle(every)
    picked: list[dict[str, Any]] = []
    per_session: dict[str, int] = {}

    # ASSUMPTION: the gate ran in too few sessions to hold enough requests to
    # see something, so that group draws from every session.
    def take(
        group: str, want: int, ok: Any, pool: list[dict[str, Any]] = gated
    ) -> None:
        n = 0
        for t in pool:
            if n == want:
                return
            if t in picked or per_session.get(t["session"], 0) >= 2 or not ok(t):
                continue
            picked.append({**t, "group": group, "id": f"o{len(picked):03d}"})
            per_session[t["session"]] = per_session.get(t["session"], 0) + 1
            n += 1

    for lo, hi in BANDS:
        take(
            f"{lo}-{hi}",
            PER_BAND,
            lambda t, lo=lo, hi=hi: (
                t["request"] and not t["by_event"] and lo <= words(t["text"]) < hi
            ),
        )
    take("event", EVENTS, lambda t: t["by_event"])
    take(
        "show",
        SHOWS,
        lambda t: (
            t["request"]
            and not t["by_event"]
            and SHOW.search(t["request"])
            and words(t["text"]) >= 120
        ),
        every,
    )
    OUT.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(picked, indent=1), encoding="utf-8")
    print(
        f"ordinary pool {len(gated)} gated, {len(every)} in all, picked {len(picked)}"
    )
    return picked


def read_all(
    jobs: list[tuple[dict[str, Any], str, str, int]],
) -> dict[tuple[str, str, int], dict[str, Any]]:
    with cf.ThreadPoolExecutor(8) as pool:
        got = list(
            pool.map(
                lambda j: reader.read(j[0], j[1], j[2], j[3], OUT / j[0]["id"]), jobs
            )
        )
    return {(r["case"], r["arm"], r["k"]): r for r in got}


def cases() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    picked = reader.picked()
    return (
        [c for c in picked if c["id"] in RATED],
        [c for c in picked if c["id"] not in RATED],
    )


def do_reads() -> None:
    six, drafts = cases()
    jobs = [(c, "draft", c["draft"], k) for c in six for k in (1, 2)]
    jobs += [(c, "accepted", c["accepted"], 1) for c in six]
    jobs += [(c, "draft", c["draft"], 1) for c in drafts]
    jobs += [(t, "final", t["text"], 1) for t in ordinary()]
    by = read_all(jobs)
    back = [
        (c, "back", by[(c["id"], "draft", 1)]["wanted"], 1)
        for c in six + drafts
        if by.get((c["id"], "draft", 1), {}).get("wanted")
    ]
    read_all(back)
    errors = [r for r in list(by.values()) if r.get("error")]
    print(
        f"reads done, {len(errors)} errors"
        + "".join(f"\n  {r['case']} {r['arm']}: {r['error']}" for r in errors)
    )


def cached(case_id: str, arm: str, k: int = 1) -> dict[str, Any]:
    path = OUT / case_id / f"{arm}__r{k}.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else {}


def rewrite(case: dict[str, Any]) -> dict[str, Any]:
    path = OUT / case["id"] / "rewrite.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    first = cached(case["id"], "draft")
    review = gate_verdict.judge(case["draft"], first["reply"])
    feedback = (
        gate_reader.load_prompt("feedback")
        .replace("{wanted}", review.wanted)
        .replace("{notes}", review.notes)
    )
    prompt = (
        "You have been working for the owner of a software project. Their request this turn was:\n\n"
        f"{case['request']}\n\nYou ended the turn with this message:\n\n{case['draft']}\n\n"
        f"A Stop hook blocked the stop and sent you this:\n\n{feedback}\n\n"
        "Reply with the message you send the owner now, and nothing else."
    )
    with tempfile.TemporaryDirectory() as empty:
        r = subprocess.run(
            REWRITE_ARGS,
            input=prompt,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=300,
            env=gate_reader.reader_env(),
            cwd=empty,
        )
    if r.returncode != 0:
        return {"error": (r.stderr.strip() or r.stdout.strip())[:300]}
    out = {"wanted": review.wanted, "text": r.stdout.strip()}
    path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    return out


def do_rewrites() -> None:
    six, drafts = cases()
    blocked = [c for c in six + drafts if cached(c["id"], "draft").get("reason")]
    with cf.ThreadPoolExecutor(6) as pool:
        made = list(pool.map(rewrite, blocked))
    jobs = [
        (c, "rewrite", m["text"], 1)
        for c, m in zip(blocked, made, strict=False)
        if m.get("text")
    ]
    read_all(jobs)
    print(
        f"rewrites {len(jobs)} of {len(blocked)} blocked drafts"
        + "".join(
            f"\n  {c['id']}: {m['error']}"
            for c, m in zip(blocked, made, strict=False)
            if m.get("error")
        )
    )


def do_control() -> None:
    """The ordinary finals read with master's reader prompt, to tell which
    blocks the change causes (arm final_old)."""
    old = subprocess.run(
        [
            "git",
            "-C",
            str(reader.HOOKS.parent),
            "show",
            "origin/master:plugins/readability-gate/prompts/reader.md",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout.strip()
    original = gate_reader.load_prompt
    gate_reader.load_prompt = lambda name: old if name == "reader" else original(name)
    read_all([(t, "final_old", t["text"], 1) for t in ordinary()])


def verdict(r: dict[str, Any]) -> str:
    if not r:
        return "missing"
    if r.get("error"):
        return "error"
    return "pass" if r["passed"] else f"FAIL {r['reason']}"


def report() -> None:
    six, drafts = cases()
    summary: dict[str, Any] = {"six": [], "drafts": [], "ordinary": [], "rewrite": []}
    print(
        "SIX rated drafts (WANTED words r1, r2 | accepted final | read-back | Dependabot kept)"
    )
    for c in six:
        d1, d2, acc, back = (
            cached(c["id"], *a)
            for a in (("draft", 1), ("draft", 2), ("accepted", 1), ("back", 1))
        )
        dep = (
            [("Dependabot" in (d.get("wanted") or "")) for d in (d1, d2)]
            if c["id"] == "d0030"
            else ""
        )
        print(
            f"  {c['id']}: {words(d1.get('wanted') or '')}, {words(d2.get('wanted') or '')} | "
            f"{verdict(acc)} | {verdict(back)} | {dep}"
        )
        summary["six"].append(
            {
                "id": c["id"],
                "draft_1": d1.get("wanted"),
                "draft_2": d2.get("wanted"),
                "accepted": verdict(acc),
                "back": verdict(back),
            }
        )
    print(
        "\nDRAFTS outside the six (draft words -> WANTED words | draft verdict | read-back)"
    )
    for c in drafts:
        d1, back = cached(c["id"], "draft"), cached(c["id"], "back")
        w = words(d1.get("wanted") or "")
        print(
            f"  {c['id']}: {words(c['draft'])} -> {w} ({w / max(words(c['draft']), 1):.2f}) | "
            f"{verdict(d1)} | {verdict(back)}"
        )
        summary["drafts"].append(
            {
                "id": c["id"],
                "request": c["request"],
                "draft": c["draft"],
                "wanted": d1.get("wanted"),
                "verdict": verdict(d1),
                "back": verdict(back),
            }
        )
    print("\nORDINARY finals the old gate passed (group: blocked / n)")
    rows = ordinary()
    for group in dict.fromkeys(t["group"] for t in rows):
        mine = [t for t in rows if t["group"] == group]
        vs = [verdict(cached(t["id"], "final")) for t in mine]
        olds = [verdict(cached(t["id"], "final_old")) for t in mine]
        print(
            f"  {group}: new {sum(v.startswith('FAIL') for v in vs)} / {len(mine)}, "
            f"old {sum(v.startswith('FAIL') for v in olds)}  "
            + ", ".join(
                f"{t['id']}={words(t['text'])}w {v} (old {o})"
                for t, v, o in zip(mine, vs, olds, strict=False)
            )
        )
    for t in rows:
        r = cached(t["id"], "final")
        summary["ordinary"].append(
            {
                "id": t["id"],
                "group": t["group"],
                "request": t["request"],
                "by_event": t["by_event"],
                "text": t["text"],
                "verdict": verdict(r),
                "size": r.get("size"),
                "wanted": r.get("wanted"),
                "problems": r.get("problems"),
            }
        )
    print("\nREWRITES (WANTED words -> rewrite words, ratio | gate on the rewrite)")
    for c in six + drafts:
        path = OUT / c["id"] / "rewrite.json"
        if not path.exists():
            continue
        m = json.loads(path.read_text(encoding="utf-8"))
        ww, rw = words(m["wanted"]), words(m["text"])
        r = cached(c["id"], "rewrite")
        print(f"  {c['id']}: {ww} -> {rw} ({rw / max(ww, 1):.2f}) | {verdict(r)}")
        summary["rewrite"].append(
            {
                "id": c["id"],
                "wanted": m["wanted"],
                "text": m["text"],
                "ratio": rw / max(ww, 1),
                "verdict": verdict(r),
            }
        )
    (OUT / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")


if __name__ == "__main__":
    {
        "reads": do_reads,
        "rewrites": do_rewrites,
        "control": do_control,
        "report": report,
    }[sys.argv[1]]()
