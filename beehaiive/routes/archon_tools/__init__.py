"""What Archon's HTTP API lacks, done through its CLI and files.

Triggers and schedules exist only in the CLI, so the console's Triggers page
reads and writes binding files and runs fixed `archon trigger` commands here.
The Pipeline page reads archon-home's ledger of where each open issue stands.
The runs list asks what each run did, read from the run's terminal record.
"""

from __future__ import annotations

from fastapi import APIRouter

from . import bindings, fires, outcomes, pipeline, restart, schedules

router = APIRouter(prefix="/api/archon")
router.include_router(bindings.router)
router.include_router(fires.router)
router.include_router(schedules.router)
router.include_router(restart.router)
router.include_router(pipeline.router)
router.include_router(outcomes.router)
