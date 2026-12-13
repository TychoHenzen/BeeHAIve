"""Replay the readability gate's reader on any message for a test case.

Imports the gate's own code read-only from the dod-guard source repo, so the
input, the reader prompt and model, and the verdict (including its too-long
rule) match the live gate. Replies are cached under runs/reader/<case>/.

    python reader.py calibrate     # drafts and accepted finals, two reads each
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
HOOKS = (
    Path.home() / "mcp-servers" / "dod-guard" / "plugins" / "readability-gate" / "hooks"
)
sys.path.insert(0, str(HOOKS))
import gate_input  # noqa: E402
import gate_reader  # noqa: E402
import gate_transcript  # noqa: E402
import gate_verdict  # noqa: E402

CACHE = HERE / "runs" / "reader"
TOOLS = gate_input.own_tools()


def picked() -> list[dict[str, Any]]:
    return json.loads((HERE / "data" / "picked.json").read_text(encoding="utf-8"))


def read(
    case: dict[str, Any], arm: str, message: str, k: int, cache_dir: Path | None = None
) -> dict[str, Any]:
    """The gate's review of `message` as the end of `case`'s turn; cached
    under cache_dir, or runs/reader/<case>/ by default."""
    path = (cache_dir or CACHE / case["id"]) / f"{arm}__r{k}.json"
    if path.exists():
        return json.loads(path.read_text(encoding="utf-8"))
    seen = gate_transcript.Seen(
        request=case["request"],
        by_event=bool(case["by_event"]),
        last_read=case["last_read"],
    )
    out: dict[str, Any] = {"case": case["id"], "arm": arm, "k": k}
    try:
        reply = gate_reader.ask_reader(gate_input.build_input(message, seen, TOOLS))
        review = gate_verdict.judge(message, reply)
        out.update(
            reply=reply,
            passed=not review.reason,
            reason=review.reason,
            size=review.size,
            wanted=review.wanted,
            problems=gate_verdict.sections(reply).get("PROBLEMS", ""),
        )
    except (RuntimeError, OSError, ValueError) as exc:  # a garbled or failed review
        out.update(error=str(exc)[:300])
        return out  # not cached, so a rerun retries it
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(out, indent=1), encoding="utf-8")
    return out


def problem_count(problems: str) -> int:
    if gate_verdict.none_listed(problems):
        return 0
    return sum(1 for line in problems.splitlines() if "|" in line)


def read_all(
    jobs: list[tuple[dict[str, Any], str, str, int]], workers: int = 6
) -> list[dict[str, Any]]:
    with cf.ThreadPoolExecutor(workers) as pool:
        return list(pool.map(lambda j: read(*j), jobs))


def calibrate() -> None:
    jobs = [
        (c, arm, c[arm], k)
        for c in picked()
        for arm in ("draft", "accepted")
        for k in (1, 2)
    ]
    results = read_all(jobs)
    for arm in ("draft", "accepted"):
        rs = [r for r in results if r["arm"] == arm and "error" not in r]
        print(
            f"{arm}: pass {sum(r['passed'] for r in rs)}/{len(rs)}, "
            f"mean problems {sum(problem_count(r['problems']) for r in rs) / max(1, len(rs)):.1f}, "
            f"errors {sum(1 for r in results if r['arm'] == arm and 'error' in r)}"
        )
    for r in results:
        if "error" in r:
            print("error", r["case"], r["arm"], r["error"][:150])


if __name__ == "__main__":
    if sys.argv[1:] == ["calibrate"]:
        calibrate()
