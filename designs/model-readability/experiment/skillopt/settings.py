"""Machine paths and fixed numbers shared by the SkillOpt adapter and checks."""

from __future__ import annotations

import os
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRATCH = Path(
    os.environ.get(
        "BLIND_SCRATCH",
        r"C:\Users\siriu\AppData\Local\Temp\claude\798d703c53bc9a73"
        r"\6c80f832-6a36-4ddc-ac51-0e1bb51397c2\scratchpad",
    )
)

# The parser stack runs in the system Python with these extra library paths.
SCORER_PYTHON = r"C:\Python313\python.exe"
SCORER_PYTHONPATH = os.pathsep.join(str(SCRATCH / d) for d in ("trflib", "pylib"))
NLTK_DIR = str(SCRATCH / "nltk_data")
STATS = str(HERE.parent / "results" / "skill-baseline.json")
WORK = SCRATCH / "work-skillopt"

# The aim the owner set: -1 on the composite, where Opus 4.5 and Sonnet 4.5
# land on the entanglement question (-1.05 and -1.04).
TARGET = -1.0
# A rewrite must keep this share of the source's claims, or it scores zero.
MIN_COVERAGE = 0.9
# A rewrite longer than this multiple of its source loses reward.
MAX_LENGTH_RATIO = 1.25
