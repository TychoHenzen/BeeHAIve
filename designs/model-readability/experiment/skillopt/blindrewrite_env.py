"""SkillOpt environment: optimize the blind-rewrite prose agents for readability.

One rollout rewrites one source passage with the current skill document
(extractor section, then blind writer section; see skill_rollout.py), then
scores the rewrite:

  coverage   share of the source's gold claims the rewrite keeps, judged by a
             fixed model (claims.py). Below MIN_COVERAGE the rollout scores 0.
  composite  the study's readability composite, on the one-page design's
             scale: zero is the 15-model average, lower is easier.
  length     words in the rewrite over words in the source.

soft = clamp(0.5 - (composite - TARGET) / 6, 0, 1), scaled down past
MAX_LENGTH_RATIO, and 0 when coverage fails. It is linear in the composite,
so the val gate compares mean readability directly. hard = 1 only when the
rewrite keeps its claims, stays in length and reaches TARGET.
"""

from __future__ import annotations

import concurrent.futures as cf
import json
import sys
import threading
from pathlib import Path
from typing import Any

from skillopt.datasets.base import BatchSpec, SplitDataLoader
from skillopt.envs.base import EnvAdapter
from skillopt.envs.task_output import confined_task_output_dir

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import settings  # noqa: E402
from claims import judge  # noqa: E402
from readability_client import ReadabilityClient  # noqa: E402
from skill_rollout import rollout as skill_rollout  # noqa: E402

MEASURE_NAMES = {
    "orc_overt": "object relative clauses with a relativizer (the claim that you test)",
    "orc_reduced": "object relative clauses without one (the claim you test)",
    "stacked": "stacked noun modifiers (quantum state measurement result)",
    "deplen": "long distances between words that depend on each other",
    "denominal": "nouns made from verbs (the measurement of, the transmission)",
    "inanimate": "things as subjects of actions people do (the result shows, the experiment decides)",
}


class BlindRewriteLoader(SplitDataLoader):
    def load_split_items(self, split_path: str) -> list[dict[str, Any]]:
        files = sorted(Path(split_path).glob("*.json"))
        if not files:
            raise FileNotFoundError(f"no items file in {split_path}")
        return json.loads(files[0].read_text(encoding="utf-8"))


class BlindRewriteAdapter(EnvAdapter):
    def __init__(
        self,
        split_dir: str = "",
        data_path: str = "",
        split_mode: str = "split_dir",
        split_ratio: str = "2:1:1",
        split_seed: int = 42,
        split_output_dir: str = "",
        workers: int = 6,
        analyst_workers: int = 2,
        failure_only: bool = False,
        minibatch_size: int = 3,
        edit_budget: int = 4,
        seed: int = 42,
        limit: int = 0,
        writer_model: str = "sonnet",
    ) -> None:
        self.workers = workers
        self.writer_model = writer_model
        self.analyst_workers = analyst_workers
        self.failure_only = failure_only
        self.minibatch_size = minibatch_size
        self.edit_budget = edit_budget
        self.dataloader = BlindRewriteLoader(
            split_dir=split_dir,
            data_path=data_path,
            split_mode=split_mode,
            split_ratio=split_ratio,
            split_seed=split_seed,
            split_output_dir=split_output_dir,
            seed=seed,
            limit=limit,
        )
        self._scorer: ReadabilityClient | None = None
        self._scorer_lock = threading.Lock()

    def setup(self, cfg: dict[str, Any]) -> None:
        super().setup(cfg)
        self.dataloader.setup(cfg)

    def get_dataloader(self) -> BlindRewriteLoader:
        return self.dataloader

    def build_env_from_batch(
        self, batch: BatchSpec, **kwargs: Any
    ) -> list[dict[str, Any]]:
        return list(batch.payload or [])

    def build_train_env(
        self, batch_size: int, seed: int, **kwargs: Any
    ) -> list[dict[str, Any]]:
        return self.build_env_from_batch(
            self.dataloader.build_train_batch(
                batch_size=batch_size, seed=seed, **kwargs
            )
        )

    def build_eval_env(
        self, env_num: int, split: str, seed: int, **kwargs: Any
    ) -> list[dict[str, Any]]:
        return self.build_env_from_batch(
            self.dataloader.build_eval_batch(
                env_num=env_num, split=split, seed=seed, **kwargs
            )
        )

    def get_task_types(self) -> list[str]:
        items = (
            self.dataloader.train_items
            + self.dataloader.val_items
            + self.dataloader.test_items
        )
        return sorted({str(i.get("task_type", "")) for i in items})

    def scorer(self) -> ReadabilityClient:
        with self._scorer_lock:
            if self._scorer is None:
                self._scorer = ReadabilityClient(
                    settings.SCORER_PYTHON,
                    settings.SCORER_PYTHONPATH,
                    settings.STATS,
                    settings.NLTK_DIR,
                )
            return self._scorer

    def rollout(
        self,
        env_manager: list[dict[str, Any]],
        skill_content: str,
        out_dir: str,
        **kwargs: Any,
    ) -> list[dict[str, Any]]:
        self.scorer()  # start the parser before the threads need it
        return self.run_all(env_manager, skill_content, out_dir)

    def run_all(
        self, env_manager: list[dict[str, Any]], skill_content: str, out_dir: str
    ) -> list[dict[str, Any]]:
        """Run _one on every item in parallel, each in its own task folder."""
        # Resolve and create every task folder before the threads start. On
        # Windows, os.path.realpath (inside confined_task_output_dir) can return
        # a \\?\-prefixed path while another thread is creating a sibling folder,
        # and the confinement check then fails with "Paths don't have the same drive".
        dirs: list[Path] = []
        for item in env_manager:
            task_dir = Path(
                confined_task_output_dir(out_dir, str(item["id"]), map_unsafe=True)
            )
            task_dir.mkdir(parents=True, exist_ok=True)
            dirs.append(task_dir)
        with cf.ThreadPoolExecutor(self.workers) as pool:
            return list(
                pool.map(
                    lambda pair: self._one(pair[0], skill_content, pair[1]),
                    zip(env_manager, dirs, strict=False),
                )
            )

    def _one(self, item: dict[str, Any], skill: str, task_dir: Path) -> dict[str, Any]:
        base = {
            "id": str(item["id"]),
            "task_type": item.get("task_type", ""),
            "task_description": item["question"],
            "n_turns": 2,
        }
        try:
            res = skill_rollout(
                skill,
                item["question"],
                item["source"],
                task_dir / "calls",
                settings.WORK,
                writer_model=self.writer_model,
            )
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
                "content": "Source passage, shown to the extractor only:\n\n"
                + item["source"],
            },
            {
                "role": "extractor",
                "content": res.get("contract") or "(no contract returned)",
            },
            {"role": "writer", "content": res.get("reply") or "(no reply)"},
        ]
        passage = res.get("passage")
        if not isinstance(passage, str):
            reason = (
                "the extractor returned nothing"
                if res.get("stage") == "extract"
                else "the writer did not return its passage between <passage> lines"
            )
            conversation.append({"role": "system", "content": f"FAILED: {reason}"})
            (task_dir / "conversation.json").write_text(
                json.dumps(conversation, indent=1), encoding="utf-8"
            )
            return {**base, "hard": 0, "soft": 0.0, "fail_reason": reason}

        read = self.scorer().score(passage)
        cov = judge(item["claims"], passage, task_dir / "judge", settings.WORK)
        composite = float(read["composite"])
        ratio = len(passage.split()) / max(1, int(item["source_words"]))
        soft = min(1.0, max(0.0, 0.5 - (composite - settings.TARGET) / 6))
        if ratio > settings.MAX_LENGTH_RATIO:
            soft *= max(0.0, 1 - 2 * (ratio - settings.MAX_LENGTH_RATIO))
        kept = float(cov["coverage"]) >= settings.MIN_COVERAGE
        if not kept:
            soft = 0.0
        hard = int(
            kept and composite <= settings.TARGET and ratio <= settings.MAX_LENGTH_RATIO
        )

        z: dict[str, float] = read["z"]
        worst = sorted(z, key=lambda m: z[m], reverse=True)
        notes = [
            f"readability composite {composite:+.2f} (target {settings.TARGET:+.2f} or lower; "
            f"0 is the 15-model average, lower is easier)",
            "measure z-scores, highest first: "
            + "; ".join(f"{MEASURE_NAMES[m]} {z[m]:+.2f}" for m in worst),
            f"claim coverage {cov['coverage']:.2f} (needs {settings.MIN_COVERAGE:.2f})",
            f"length {ratio:.2f} x source (limit {settings.MAX_LENGTH_RATIO:.2f})",
        ]
        notes += [f"lost claim - {x}" for x in cov["lost"][:8]]
        conversation.append({"role": "system", "content": "\n".join(notes)})
        (task_dir / "conversation.json").write_text(
            json.dumps(conversation, indent=1), encoding="utf-8"
        )
        reasons: list[str] = []
        if not kept:
            reasons.append(f"lost claims (coverage {cov['coverage']:.2f})")
        if composite > settings.TARGET:
            reasons.append(
                f"too hard to read (composite {composite:+.2f}, worst: {MEASURE_NAMES[worst[0]]})"
            )
        if ratio > settings.MAX_LENGTH_RATIO:
            reasons.append(f"too long ({ratio:.2f} x source)")
        return {
            **base,
            "hard": hard,
            "soft": soft,
            "fail_reason": "; ".join(reasons),
            "composite": composite,
            "coverage": cov["coverage"],
            "length_ratio": ratio,
            "words": len(passage.split()),
        }
