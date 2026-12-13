"""Build the owner's blind rating set: six rejected drafts, each with three
rewrites in shuffled order, labelled A, B and C.

The three rewrites per draft:
  accepted  the message the turn ended with once the gate let it through
  wanted    the gate reader's own WANTED rewrite (read 1)
  trained   the trained blind rewrite (runs/best, sample 1)

The key (which letter is which arm) goes to runs/rating/key.json and never
into the page. The page data goes to runs/rating/page_data.json; with
--html TEMPLATE OUT it is also embedded into the page template.

    python build_rating.py [--html rating_page.html OUT.html]
"""

from __future__ import annotations

import json
import random
import re
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "skillopt"))
from arms import RUNS, texts  # noqa: E402
from reader import picked  # noqa: E402
from skill_rollout import MODEL, passage_of, result_text  # noqa: E402

CASES = ("d0002", "d0030", "d0077", "d0078", "d0059", "d0056")
SEED = 20261126
OUT = RUNS / "rating"
# Anything that looks like an address, key or token must not reach the page.
LEAK = re.compile(
    r"[\w.+-]+@[\w-]+\.[\w.]+|gh[pousr]_\w{20,}|sk-[\w-]{20,}|AKIA[0-9A-Z]{16}"
)


def trained(case_id: str) -> str | None:
    path = RUNS / "best" / case_id / "write" / f"{MODEL}__none__s1.json"
    reply = result_text(path) if path.exists() else None
    return passage_of(reply) if reply else None


def build() -> tuple[list[dict[str, Any]], dict[str, dict[str, str]]]:
    by_id = {c["id"]: c for c in picked()}
    rng = random.Random(SEED)
    items: list[dict[str, Any]] = []
    key: dict[str, dict[str, str]] = {}
    for n, case_id in enumerate(CASES, 1):
        case = by_id[case_id]
        arms = texts(case)
        versions = {
            "accepted": arms["accepted"],
            "wanted": arms.get("wanted1"),
            "trained": trained(case_id),
        }
        missing = [arm for arm, text in versions.items() if not text]
        if missing:
            raise SystemExit(f"{case_id}: no text for {missing}")
        order = list(versions)
        rng.shuffle(order)
        key[case_id] = {letter: arm for letter, arm in zip("ABC", order, strict=False)}
        items.append(
            {
                "id": case_id,
                "n": n,
                "request": case["request"],
                "replied_to": case["last_read"] or "",
                "draft": case["draft"],
                "versions": [
                    {"label": letter, "text": versions[arm]}
                    for letter, arm in zip("ABC", order, strict=False)
                ],
            }
        )
    return items, key


def check(items: list[dict[str, Any]]) -> None:
    for item in items:
        blobs = [item["request"], item["replied_to"], item["draft"]] + [
            v["text"] for v in item["versions"]
        ]
        for blob in blobs:
            hit = LEAK.search(blob)
            if hit:
                raise SystemExit(
                    f"{item['id']}: possible secret or address: {hit.group(0)[:6]}..."
                )


def main() -> None:
    items, key = build()
    check(items)
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / "key.json").write_text(json.dumps(key, indent=2), encoding="utf-8")
    data = json.dumps(items, ensure_ascii=True).replace("<", "\\u003c")
    (OUT / "page_data.json").write_text(data, encoding="utf-8")
    for item in items:
        sizes = " ".join(
            f"{v['label']}={len(v['text'].split())}" for v in item["versions"]
        )
        print(
            f"{item['id']}: request {len(item['request'].split())}w, replied_to "
            f"{len(item['replied_to'].split())}w, draft {len(item['draft'].split())}w, {sizes}"
        )
    if len(sys.argv) == 4 and sys.argv[1] == "--html":
        template = Path(sys.argv[2]).read_text(encoding="utf-8")
        if template.count("__DATA__") != 1:
            raise SystemExit("template needs exactly one __DATA__")
        Path(sys.argv[3]).write_text(
            template.replace("__DATA__", data), encoding="utf-8"
        )
        print(f"page written: {sys.argv[3]}")


if __name__ == "__main__":
    main()
