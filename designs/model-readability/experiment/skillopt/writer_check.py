"""Is the writer model, not the skill text, what limits readability?

Reruns the seed skill on the validation items with only the blind writer's
model swapped. Each item reuses the extractor contract from the SkillOpt
baseline (copied in, so run_one's cache returns it unchanged), so the only
difference from the baseline is the model that writes the passage.

Run with the SkillOpt venv's Python:
    python writer_check.py claude-sonnet-4-5
"""

from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import settings  # noqa: E402

sys.path.insert(0, str(settings.SCRATCH / "skillopt-repo"))
from blindrewrite_env import BlindRewriteAdapter  # noqa: E402
from skillopt.envs.task_output import confined_task_output_dir  # noqa: E402

BASELINE = HERE / "out" / "selection_eval_baseline"


def main() -> None:
    writer = sys.argv[1]
    out = HERE / "out_checks" / f"writer-{writer}"
    items: list[dict[str, Any]] = json.loads(
        (HERE / "data" / "val" / "items.json").read_text(encoding="utf-8")
    )
    for item in items:
        src = (
            Path(
                confined_task_output_dir(
                    str(BASELINE), str(item["id"]), map_unsafe=True
                )
            )
            / "calls"
            / "extract"
        )
        dst = (
            Path(confined_task_output_dir(str(out), str(item["id"]), map_unsafe=True))
            / "calls"
            / "extract"
        )
        if not dst.exists():
            shutil.copytree(src, dst)
    adapter = BlindRewriteAdapter(
        split_dir=str(HERE / "data"), workers=12, writer_model=writer
    )
    seed = (HERE / "seed_skill.md").read_text(encoding="utf-8")
    results = adapter.rollout(items, seed, str(out))
    rows = [
        {
            k: r.get(k)
            for k in (
                "id",
                "composite",
                "coverage",
                "length_ratio",
                "soft",
                "fail_reason",
            )
        }
        for r in results
    ]
    (out / "summary.json").write_text(json.dumps(rows, indent=1), encoding="utf-8")
    for r in rows:
        print(
            r["id"],
            r["composite"],
            r["coverage"],
            r["length_ratio"] and round(float(r["length_ratio"]), 2),
        )
    scored = [r for r in results if r.get("composite") is not None]
    n = max(1, len(scored))
    print(
        f"mean composite {sum(float(r['composite']) for r in scored) / n:+.2f}  "
        f"mean coverage {sum(float(r['coverage']) for r in scored) / n:.2f}  "
        f"mean soft {sum(float(r['soft']) for r in results) / max(1, len(results)):.4f}  "
        f"scored {len(scored)}/{len(results)}"
    )


if __name__ == "__main__":
    main()
