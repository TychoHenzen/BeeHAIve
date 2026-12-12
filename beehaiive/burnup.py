"""The Burn-up page: when each Archon project's issues were opened and closed."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass

from .archon.cli import ArchonCli, ArchonCliError, Runner, run_process
from .records import Record, as_dict, as_list, get_str
from .repos import Repository, parse_remote

# GitHub is read again once an answer is this old.
REFRESH_SECONDS = 300.0
# A repository with thousands of issues and pull requests takes many pages.
_GH_TIMEOUT = 120.0
_PARALLEL = 6
# One line per issue: when it was opened and closed. The issues list also holds
# pull requests, which are not work items.
_JQ = '.[] | select(has("pull_request") | not) | "\\(.created_at) \\(.closed_at)"'


@dataclass(frozen=True)
class _Issues:
    read_at: float
    opened: list[str]
    closed: list[str]


def _parse(output: str) -> tuple[list[str], list[str]]:
    opened: list[str] = []
    closed: list[str] = []
    for line in output.splitlines():
        created, _, ended = line.strip().partition(" ")
        if not created:
            continue
        opened.append(created[:10])
        if ended and ended != "null":
            closed.append(ended[:10])
    return opened, closed


class BurnupReader:
    """Read every Archon repository project's issues from GitHub over REST."""

    def __init__(
        self,
        cli: ArchonCli,
        run: Runner = run_process,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._cli = cli
        self._run = run
        self._clock = clock
        # One reading at a time, so two open tabs do not ask GitHub twice.
        self._lock = threading.Lock()
        self._kept: dict[str, _Issues] = {}

    def read(self) -> Record:
        """Raises ArchonCliError when Archon cannot list its projects."""
        with self._lock:
            repos = self._repositories()
            with ThreadPoolExecutor(max_workers=_PARALLEL) as pool:
                rows = list(pool.map(self._one, repos))
        return {"repositories": rows}

    def _repositories(self) -> list[Repository]:
        document = as_dict(self._cli.json(["project", "list"]))
        found: dict[str, Repository] = {}
        for item in as_list(document.get("projects") if document else None):
            project = as_dict(item)
            # parse_remote accepts only a GitHub URL, so a folder project is
            # skipped and nothing else becomes part of gh's arguments.
            repo = parse_remote(get_str(project, "repository_url") or "")
            if repo is not None:
                found[repo.full_name] = repo
        return [found[name] for name in sorted(found, key=str.lower)]

    def _one(self, repo: Repository) -> Record:
        kept = self._kept.get(repo.full_name)
        error: str | None = None
        if kept is None or self._clock() - kept.read_at >= REFRESH_SECONDS:
            try:
                kept = self._fetch(repo)
                self._kept[repo.full_name] = kept
            except ArchonCliError as failure:
                # The last good answer stays, and the page says it is old.
                error = failure.message
        return {
            "name": repo.full_name,
            "url": repo.url,
            "opened": kept.opened if kept else None,
            "closed": kept.closed if kept else None,
            "error": error,
        }

    def _fetch(self, repo: Repository) -> _Issues:
        path = f"repos/{repo.full_name}/issues?state=all&per_page=100"
        result = self._run(
            ["gh", "api", "--paginate", path, "--jq", _JQ], None, _GH_TIMEOUT
        )
        if not result.ok:
            said = result.stderr.strip().splitlines()
            raise ArchonCliError(said[0] if said else "gh could not read the issues.")
        return _Issues(self._clock(), *_parse(result.stdout))
