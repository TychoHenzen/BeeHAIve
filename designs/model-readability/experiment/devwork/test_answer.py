"""Replay the gate with the answer-only reader prompt (answer_reader.md) on the
six rated drafts. Nothing in the dod-guard source changes: the variant is
swapped in by patching gate_reader.load_prompt for this process only.

Per draft:
  draft r1, r2      the reader's WANTED for the rejected draft, two reads
  accepted r1       the new verdict on the message the old loop let through
  back r1           WANTED (from draft r1) read again as the message; it must
                    pass and come back nearly unchanged, or the loop never
                    settles inside the hook's time limit

Reads are cached under runs/answer/<case>/.

    python test_answer.py
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import gate_reader  # noqa: E402
import reader  # noqa: E402  (puts the gate's hooks folder on sys.path)

CASES = ("d0002", "d0030", "d0077", "d0078", "d0059", "d0056")
VARIANT = (HERE / "answer_reader.md").read_text(encoding="utf-8").strip()
OUT = HERE / "runs" / "answer"
_original_load = gate_reader.load_prompt


def load_prompt(name: str) -> str:
    return VARIANT if name == "reader" else _original_load(name)


gate_reader.load_prompt = load_prompt


def words(text: str) -> int:
    return len(text.split())


def main() -> None:
    cases = [c for c in reader.picked() if c["id"] in CASES]
    first = [(c, "draft", c["draft"], k, OUT / c["id"]) for c in cases for k in (1, 2)]
    first += [(c, "accepted", c["accepted"], 1, OUT / c["id"]) for c in cases]
    got = _read_all(first)
    by = {(r["case"], r["arm"], r["k"]): r for r in got}
    back_jobs = [
        (c, "back", by[(c["id"], "draft", 1)]["wanted"], 1, OUT / c["id"])
        for c in cases
        if by.get((c["id"], "draft", 1), {}).get("wanted")
    ]
    for r in _read_all(back_jobs):
        by[(r["case"], r["arm"], r["k"])] = r
    summary: list[dict[str, Any]] = []
    for c in cases:
        cid = c["id"]
        row = {"id": cid, "request": c["request"]}
        for key in (("draft", 1), ("draft", 2), ("accepted", 1), ("back", 1)):
            r = by.get((cid, *key), {})
            row["_".join(map(str, key))] = {
                k: r.get(k) for k in ("passed", "reason", "size", "wanted", "error")
            }
        summary.append(row)
        d1, d2, acc, back = (
            row[k] for k in ("draft_1", "draft_2", "accepted_1", "back_1")
        )
        print(
            f"{cid}: draft {d1['size']} / {d2['size']}  accepted {'pass' if acc['passed'] else 'FAIL ' + str(acc['reason'])} {acc['size']}"
            f"  back {'pass' if back['passed'] else 'FAIL ' + str(back['reason'])} {back['size']}"
            + (
                f"  errors {[x['error'] for x in (d1, d2, acc, back) if x.get('error')]}"
                if any(x.get("error") for x in (d1, d2, acc, back))
                else ""
            )
        )
    (OUT / "summary.json").write_text(json.dumps(summary, indent=1), encoding="utf-8")


def _read_all(
    jobs: list[tuple[dict[str, Any], str, str, int, Path]],
) -> list[dict[str, Any]]:
    import concurrent.futures as cf

    with cf.ThreadPoolExecutor(8) as pool:
        return list(pool.map(lambda j: reader.read(*j), jobs))


if __name__ == "__main__":
    main()
