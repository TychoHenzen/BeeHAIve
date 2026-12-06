"""A session index over a projects folder in tmp_path, with git and gh faked."""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path

from beehaiive.repos import RepoResolver
from beehaiive.sessions import SessionIndex
from tests.session_fixture.clock import Clock
from tests.session_fixture.runner import PROJECTS, Runner
from tests.session_fixture.tree import SESSION, Tree, touch

__all__ = ["PROJECTS", "SESSION", "Clock", "Runner", "Tree", "make_index", "touch"]


def make_index(root: Path, clock: Clock, runner: Runner | None = None) -> SessionIndex:
    return SessionIndex(
        root, timedelta(hours=1), resolver=RepoResolver(runner or Runner()), clock=clock
    )
