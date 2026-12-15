from __future__ import annotations

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
from datetime import timedelta

import httpx2
from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.responses import Response
from starlette.types import Scope

from .archon.cli import ArchonCli
from .archon.outcome_reader import OutcomeReader
from .archon.pause_record import PauseRecord, default_pause_path
from .archon.pipeline import PipelineReader
from .archon.receipts import ReceiptReader
from .archon.scheduler import Scheduler
from .archon.triggers import TriggerStore
from .burnup import BurnupReader
from .config import CoreConfig
from .configfiles.policy import PolicyReader, registry_policy
from .configfiles.workspace import ConfigFiles
from .guard import LocalRequestGuard
from .pace import PaceMonitor
from .routes import ROUTERS
from .routes.system import WEB_DIR
from .sessions import SessionIndex
from .workflows import WorkflowLibrary
from .workflows.proposer import Proposer, default_folder


class _RevalidatedFiles(StaticFiles):
    """Static files the browser must recheck, so an upgrade shows on reload."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        response = await super().get_response(path, scope)
        response.headers["Cache-Control"] = "no-cache"
        return response


def create_app(
    config: CoreConfig | None = None,
    index: SessionIndex | None = None,
    *,
    archon_http: httpx2.AsyncClient | None = None,
    archon_cli: ArchonCli | None = None,
    scheduler: Scheduler | None = None,
    pipeline: PipelineReader | None = None,
    pause_record: PauseRecord | None = None,
    pace: PaceMonitor | None = None,
    proposer: Proposer | None = None,
    burnup: BurnupReader | None = None,
    policy: PolicyReader | None = None,
) -> FastAPI:
    config = config or CoreConfig.from_environment()
    session_index = index or SessionIndex(
        config.projects_dir, timedelta(hours=config.lookback_hours)
    )
    archon = config.archon
    http = archon_http or httpx2.AsyncClient(base_url=archon.url)

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncGenerator[None]:
        session_index.start()
        try:
            yield
        finally:
            session_index.stop()
            await http.aclose()

    app = FastAPI(title="BeeHAIve", lifespan=lifespan)
    app.state.index = session_index
    app.state.archon_settings = archon
    app.state.archon_http = http
    app.state.archon_cli = archon_cli or ArchonCli(archon.binary)
    app.state.trigger_store = TriggerStore(archon.triggers_dir)
    app.state.scheduler = scheduler or Scheduler(archon.binary)
    app.state.pipeline = pipeline or PipelineReader(archon.home)
    app.state.pause_record = pause_record or PauseRecord(default_pause_path())
    app.state.receipts = ReceiptReader(app.state.archon_cli)
    app.state.outcomes = OutcomeReader(http)
    app.state.config_files = ConfigFiles(
        config.claude, archon.home, policy or registry_policy
    )
    app.state.pace = pace or PaceMonitor(config.claude.home)
    app.state.workflows = WorkflowLibrary(archon.home)
    app.state.proposer = proposer or Proposer(
        default_folder(), config.claude.home / "settings.json"
    )
    app.state.burnup = burnup or BurnupReader(app.state.archon_cli)
    app.add_middleware(LocalRequestGuard)
    for router in ROUTERS:
        app.include_router(router)
    app.mount("/web", _RevalidatedFiles(directory=WEB_DIR), name="web")
    return app
